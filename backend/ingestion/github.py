"""GitHub REST client: repository metadata, commit resolution, tree and blobs.

Every request goes through `_get` which applies one retry policy:
transient failures back off exponentially, rate limits wait only when the
reset is close, and cancellation interrupts any wait.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import random
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable
from urllib.parse import quote

from ..analysis.evidence.redact import sanitize_message
from .transport import HttpResponse, ResponseTooLarge, Transport, TransportError

# Seed for retry jitter. Seeding per URL keeps concurrent requests apart and
# makes retry timing reproducible in tests.
JITTER_SEED = 0xC0FFEE

METADATA_MAX_BYTES = 2_000_000
TREE_MAX_BYTES = 64_000_000


class GitHubError(Exception):
    """A failure with a message that is safe to show to the user."""

    def __init__(self, message: str, status: int | None = None):
        super().__init__(sanitize_message(message))
        self.status = status


class NotFound(GitHubError):
    pass


class EmptyRepository(GitHubError):
    pass


class RateLimited(GitHubError):
    def __init__(self, message: str, reset_at: float | None):
        super().__init__(message, 403)
        self.reset_at = reset_at


class Cancelled(Exception):
    pass


@dataclass
class RequestStats:
    requests: int = 0
    retries: int = 0
    rate_limit_remaining: int | None = None
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def record(self, response: HttpResponse | None, retry: bool) -> None:
        with self._lock:
            self.requests += 1
            if retry:
                self.retries += 1
            if response is not None:
                remaining = response.headers.get('x-ratelimit-remaining')
                if remaining is not None and remaining.isdigit():
                    self.rate_limit_remaining = int(remaining)


@dataclass(frozen=True)
class Decision:
    action: str  # 'ok' | 'retry' | 'rate_limited' | 'fail'
    wait_s: float = 0.0


def classify_response(response: HttpResponse, now: float, max_wait_s: float) -> Decision:
    """Pure retry policy, separated from I/O so it can be tested exhaustively."""
    status = response.status
    if 200 <= status < 300:
        return Decision('ok')
    headers = response.headers
    if status in (403, 429):
        if headers.get('x-ratelimit-remaining') == '0':
            reset = headers.get('x-ratelimit-reset', '')
            wait = max(0.0, float(reset) - now + 1.0) if reset.isdigit() else max_wait_s + 1
            return Decision('retry', wait) if wait <= max_wait_s else Decision('rate_limited', wait)
        retry_after = headers.get('retry-after', '')
        if retry_after.isdigit():
            wait = float(retry_after)
            return Decision('retry', wait) if wait <= max_wait_s else Decision('rate_limited', wait)
        if status == 429:
            return Decision('retry')
        return Decision('fail')
    if status in (500, 502, 503, 504):
        return Decision('retry')
    return Decision('fail')


def backoff_delay(url: str, attempt: int, base_s: float = 0.5, cap_s: float = 8.0) -> float:
    ceiling = min(cap_s, base_s * (2 ** attempt))
    rng = random.Random(f'{JITTER_SEED}:{url}:{attempt}')
    return ceiling / 2 + rng.uniform(0, ceiling / 2)


class GitHubClient:
    def __init__(
        self,
        transport: Transport,
        api_base: str = 'https://api.github.com',
        token: str | None = None,
        timeout_s: float = 15.0,
        max_retries: int = 3,
        max_rate_limit_wait_s: float = 30.0,
        cancel: threading.Event | None = None,
        sleep: Callable[[float], None] | None = None,
        clock: Callable[[], float] = time.time,
    ):
        self._transport = transport
        self._api = api_base.rstrip('/')
        self._headers = {
            'Accept': 'application/vnd.github+json',
            'X-GitHub-Api-Version': '2022-11-28',
        }
        if token:
            self._headers['Authorization'] = f'Bearer {token}'
        self._timeout = timeout_s
        self._max_retries = max_retries
        self._max_wait = max_rate_limit_wait_s
        self._cancel = cancel or threading.Event()
        self._sleep = sleep
        self._clock = clock
        self.stats = RequestStats()

    @property
    def authenticated(self) -> bool:
        return 'Authorization' in self._headers

    def _wait(self, seconds: float) -> None:
        if seconds <= 0:
            return
        if self._sleep is not None:
            self._sleep(seconds)
        elif self._cancel.wait(seconds):
            raise Cancelled()
        if self._cancel.is_set():
            raise Cancelled()

    def _get(self, path: str, max_bytes: int) -> HttpResponse:
        url = f'{self._api}{path}'
        attempt = 0
        while True:
            if self._cancel.is_set():
                raise Cancelled()
            try:
                response = self._transport.get(url, self._headers, self._timeout, max_bytes)
            except ResponseTooLarge as exc:
                self.stats.record(None, retry=attempt > 0)
                raise GitHubError(f'Response for {path} too large: {exc}') from exc
            except TransportError as exc:
                self.stats.record(None, retry=attempt > 0)
                if attempt >= self._max_retries:
                    raise GitHubError(f'Network error requesting {path}: {exc}') from exc
                self._wait(backoff_delay(url, attempt))
                attempt += 1
                continue
            self.stats.record(response, retry=attempt > 0)
            decision = classify_response(response, self._clock(), self._max_wait)
            if decision.action == 'ok':
                return response
            if decision.action == 'rate_limited':
                reset = response.headers.get('x-ratelimit-reset', '')
                raise RateLimited(
                    f'GitHub API rate limit reached; resets in about {int(decision.wait_s)} s. '
                    'Set GITHUB_TOKEN for a higher limit.',
                    float(reset) if reset.isdigit() else None,
                )
            if decision.action == 'retry' and attempt < self._max_retries:
                self._wait(decision.wait_s or backoff_delay(url, attempt))
                attempt += 1
                continue
            raise self._error(path, response)

    def _error(self, path: str, response: HttpResponse) -> GitHubError:
        message = ''
        try:
            message = str(json.loads(response.body).get('message', ''))
        except (ValueError, AttributeError):
            pass
        status = response.status
        if status == 404:
            return NotFound('Repository or reference not found, or not visible with the configured credentials', 404)
        if status == 409 and 'empty' in message.lower():
            return EmptyRepository('Repository has no commits', 409)
        if status == 401:
            return GitHubError('GitHub rejected the configured token (401)', 401)
        if status == 422:
            return NotFound(f'Reference not found: {message or path}', 422)
        return GitHubError(f'GitHub returned {status} for {path}: {message or "no message"}', status)

    def _json(self, path: str, max_bytes: int = METADATA_MAX_BYTES) -> Any:
        response = self._get(path, max_bytes)
        try:
            return json.loads(response.body)
        except ValueError as exc:
            raise GitHubError(f'GitHub returned invalid JSON for {path}') from exc

    def repository(self, owner: str, repo: str) -> dict:
        return self._json(f'/repos/{owner}/{repo}')

    def resolve_commit(self, owner: str, repo: str, ref: str) -> tuple[str, str]:
        data = self._json(f'/repos/{owner}/{repo}/commits/{quote(ref, safe="/")}')
        try:
            return data['sha'], data['commit']['tree']['sha']
        except (KeyError, TypeError) as exc:
            raise GitHubError('Unexpected commit payload from GitHub') from exc

    def tree(self, owner: str, repo: str, tree_sha: str) -> tuple[list[dict], bool]:
        data = self._json(f'/repos/{owner}/{repo}/git/trees/{tree_sha}?recursive=1', TREE_MAX_BYTES)
        entries = data.get('tree') if isinstance(data, dict) else None
        if not isinstance(entries, list):
            raise GitHubError('Unexpected tree payload from GitHub')
        # GitHub's recursive tree may be incomplete. Preserve that state.
        return entries, bool(data.get('truncated'))

    def blob(self, owner: str, repo: str, sha: str, size: int) -> bytes:
        # base64 inflates by 4/3 and GitHub inserts newlines every 60 chars.
        limit = int(size * 1.4) + 8_192
        data = self._json(f'/repos/{owner}/{repo}/git/blobs/{sha}', limit)
        if data.get('encoding') != 'base64':
            raise GitHubError(f'Blob {sha[:10]} has unsupported encoding {data.get("encoding")!r}')
        try:
            content = base64.b64decode(data.get('content', ''), validate=False)
        except (binascii.Error, ValueError) as exc:
            raise GitHubError(f'Blob {sha[:10]} is not valid base64') from exc
        # The blob SHA is a content hash; checking it makes the parse cache
        # (keyed by SHA) safe against a corrupted or substituted response.
        if hashlib.sha1(b'blob %d\0' % len(content) + content).hexdigest() != sha:
            raise GitHubError(f'Blob {sha[:10]} failed its integrity check')
        return content
