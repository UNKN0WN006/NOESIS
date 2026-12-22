import threading

import pytest

from backend.ingestion.fixture import git_blob_sha
from backend.ingestion.github import (
    Cancelled, EmptyRepository, GitHubClient, GitHubError, NotFound, RateLimited, backoff_delay, classify_response,
)
from backend.ingestion.transport import HttpResponse, ResponseTooLarge, TransportError

from .conftest import API, make_transport

NOW = 1_000_000.0


def response(status, **headers):
    return HttpResponse(status=status, body=b'{"message": "x"}', headers={k.replace('_', '-'): v for k, v in headers.items()})


@pytest.mark.parametrize('resp,action', [
    (response(200), 'ok'),
    (response(502), 'retry'),
    (response(503), 'retry'),
    (response(429), 'retry'),
    (response(404), 'fail'),
    (response(403), 'fail'),
    (response(403, x_ratelimit_remaining='0', x_ratelimit_reset=str(int(NOW + 10))), 'retry'),
    (response(403, x_ratelimit_remaining='0', x_ratelimit_reset=str(int(NOW + 3600))), 'rate_limited'),
    (response(403, x_ratelimit_remaining='0'), 'rate_limited'),
    (response(403, retry_after='5'), 'retry'),
    (response(429, retry_after='600'), 'rate_limited'),
])
def test_retry_policy(resp, action):
    assert classify_response(resp, NOW, max_wait_s=30).action == action


def test_primary_rate_limit_wait_uses_reset_time():
    decision = classify_response(response(403, x_ratelimit_remaining='0', x_ratelimit_reset=str(int(NOW + 10))), NOW, 30)
    assert decision.wait_s == pytest.approx(11)


def test_backoff_is_bounded_and_deterministic():
    delays = [backoff_delay('u', attempt) for attempt in range(8)]
    assert delays == [backoff_delay('u', attempt) for attempt in range(8)]
    assert all(0 < d <= 8 for d in delays)
    assert backoff_delay('u', 2) != backoff_delay('v', 2)


def flaky(statuses):
    """Intercept that answers the first N attempts of every URL with these statuses."""
    def intercept(url, attempt):
        if attempt <= len(statuses):
            item = statuses[attempt - 1]
            return item if isinstance(item, (HttpResponse, Exception)) else response(item)
        return None
    return intercept


def client_for(transport, **kwargs):
    sleeps = []
    client = GitHubClient(transport, API, sleep=sleeps.append, clock=lambda: NOW, **kwargs)
    return client, sleeps


def test_transient_errors_are_retried_then_succeed():
    transport = make_transport(files={'a.py': 'x = 1\n'}, intercept=flaky([502, TransportError('reset')]))
    client, sleeps = client_for(transport, max_retries=3)
    assert client.repository('acme', 'widget')['default_branch'] == 'main'
    assert client.stats.requests == 3 and client.stats.retries == 2 and len(sleeps) == 2


def test_retries_are_bounded():
    transport = make_transport(files={'a.py': ''}, intercept=flaky([503] * 10))
    client, sleeps = client_for(transport, max_retries=2)
    with pytest.raises(GitHubError) as error:
        client.repository('acme', 'widget')
    assert '503' in str(error.value) and len(sleeps) == 2


def test_rate_limit_far_in_future_is_reported_not_waited():
    reset = str(int(NOW + 3600))
    transport = make_transport(files={'a.py': ''}, intercept=flaky([response(403, x_ratelimit_remaining='0', x_ratelimit_reset=reset)]))
    client, sleeps = client_for(transport)
    with pytest.raises(RateLimited) as error:
        client.repository('acme', 'widget')
    assert 'GITHUB_TOKEN' in str(error.value) and sleeps == []


def test_status_mapping():
    transport = make_transport(refs={'main': {'a.py': 'x'}, 'empty': {}})
    client, _ = client_for(transport)
    with pytest.raises(NotFound):
        GitHubClient(make_transport(files={}), API).repository('other', 'repo')
    with pytest.raises(EmptyRepository):
        client.resolve_commit('acme', 'widget', 'empty')
    with pytest.raises(NotFound):
        client.resolve_commit('acme', 'widget', 'no-such-branch')
    unauthorised = make_transport(files={}, intercept=flaky([401]))
    with pytest.raises(GitHubError, match='401'):
        client_for(unauthorised)[0].repository('acme', 'widget')


def test_blob_integrity_and_size_limits():
    content = b'print("hello")\n'
    transport = make_transport(files={'a.py': content})
    client, _ = client_for(transport)
    assert client.blob('acme', 'widget', git_blob_sha(content), len(content)) == content

    def tamper(url, attempt):
        if '/git/blobs/' in url:
            return HttpResponse(200, b'{"encoding": "base64", "content": "ZXZpbA=="}')
        return None
    tampered, _ = client_for(make_transport(files={'a.py': content}, intercept=tamper))
    with pytest.raises(GitHubError, match='integrity'):
        tampered.blob('acme', 'widget', git_blob_sha(content), len(content))

    def too_large(url, attempt):
        raise ResponseTooLarge('too big')
    big, _ = client_for(make_transport(files={'a.py': content}, intercept=too_large))
    with pytest.raises(GitHubError, match='too large'):
        big.repository('acme', 'widget')


def test_cancellation_interrupts_backoff():
    cancel = threading.Event()
    transport = make_transport(files={'a.py': ''}, intercept=flaky([503] * 5))
    client = GitHubClient(transport, API, cancel=cancel, max_retries=5, sleep=lambda s: cancel.set())
    with pytest.raises(Cancelled):
        client.repository('acme', 'widget')


def test_token_is_sent_as_bearer_and_never_in_errors():
    seen = {}

    class Recording:
        def get(self, url, headers, timeout, max_bytes):
            seen.update(headers)
            return HttpResponse(500, b'{"message": "boom"}')

    client = GitHubClient(Recording(), API, token='ghp_abcdefghijklmnopqrstuvwxyz0123', max_retries=0)
    with pytest.raises(GitHubError) as error:
        client.repository('acme', 'widget')
    assert seen['Authorization'] == 'Bearer ghp_abcdefghijklmnopqrstuvwxyz0123'
    assert 'ghp_' not in str(error.value)
