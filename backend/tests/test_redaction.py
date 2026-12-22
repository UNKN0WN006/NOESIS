import json

import pytest

from backend.analysis.evidence.redact import (
    has_token_shape, identifier_words, is_secret_name, looks_like_credential, redact, sanitize_message, sanitize_snippet,
)
from backend.analysis.parsers import parse_source
from backend.ingestion.github import GitHubError

from .conftest import make_transport, scan

SECRET_VALUES = [
    'ghp_abcdefghijklmnopqrstuvwxyz0123',
    'github_pat_11ABCDEFG0123456789_abcdefghijklmnop',
    'AKIAABCDEFGHIJKLMNOP',
    'xoxb-1234567890-abcdefghij',
    'sk_live_abcdefgh12345678',
    'sk-proj0123456789abcdefghij',
    'eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.dozjgNryP4J3jVmNHl0w5N',
]


@pytest.mark.parametrize('value', SECRET_VALUES)
def test_provider_token_shapes_are_removed_anywhere(value):
    text = f'log: received {value} from upstream'
    assert value not in redact(text)
    assert has_token_shape(value)


@pytest.mark.parametrize('line,leaked', [
    ('headers = {"Authorization": "Bearer abcdef1234567890"}', 'abcdef1234567890'),
    ('API_KEY = "sk_live_abcdefgh123"', 'sk_live_abcdefgh123'),
    ('const apiKey = "abcd1234efgh";', 'abcd1234efgh'),
    ('password: "hunter2hunter2"', 'hunter2hunter2'),
    ('url = "https://user:pa55word@db.example.com/x"', 'pa55word'),
    ('GET https://api.x.com/v1?api_key=XYZ123456&q=1', 'XYZ123456'),
    ('export DB_PASSWORD=supersecretvalue', 'supersecretvalue'),
    ('"client_secret": "s3cr3t-value-123"', 's3cr3t-value-123'),
])
def test_credentials_in_code_lines_are_removed(line, leaked):
    assert leaked not in redact(line)


@pytest.mark.parametrize('line', [
    'keyboard = "qwertyuiop"',
    'token = os.getenv("TOKEN")',
    'API_KEY = os.environ["X"]',
    'max_tokens = "4096"',
    'monkey = "bananas!!"',
])
def test_non_credentials_are_left_alone(line):
    assert redact(line) == line


def test_redaction_is_idempotent():
    for value in SECRET_VALUES:
        once = redact(f'token={value} Bearer {value}')
        assert redact(once) == once


def test_truncation_happens_after_redaction():
    # A long line whose credential straddles the truncation point must not
    # leave a recognisable prefix of the credential.
    line = 'x' * 150 + ' ghp_' + 'A' * 40
    snippet = sanitize_snippet(line, limit=160)
    assert 'AAAA' not in snippet


def test_identifier_classification():
    assert identifier_words('getAPIKey') == ['get', 'api', 'key']
    assert is_secret_name('apiKey') and is_secret_name('DB_PASSWORD') and is_secret_name('client_secret')
    assert not is_secret_name('keyboard') and not is_secret_name('max_tokens') and not is_secret_name('csrf_token')
    assert not is_secret_name('api_key_header') and not is_secret_name('TOKEN_URL')


def test_placeholders_are_not_credentials():
    assert looks_like_credential('dev-only-3f9a1c7e2b')
    for value in ('changeme123', 'your-api-key-here', 'aaaaaaaaaa', '${API_KEY}', 'https://example.com/x', 'short'):
        assert not looks_like_credential(value)


def test_v03_regression_bearer_token_in_auth_evidence_is_redacted():
    # v0.3 stored this line raw under the `auth` category.
    source = 'def call():\n    headers = {"Authorization": "Bearer abcdef1234567890"}\n    return jwt.decode(t, k)\n'
    result, _ = parse_source(source, 'Python')
    assert result.signals
    assert all('abcdef1234567890' not in s.snippet for s in result.signals)


def test_every_evidence_snippet_in_a_report_is_sanitised():
    files = {
        'app.py': 'import requests\nTOKEN = "ghp_abcdefghijklmnopqrstuvwxyz0123"\nrequests.get(url, headers={"Authorization": "Bearer zyxwvutsrqponmlk"})\n',
        'web/client.ts': 'const apiKey = "AbCdEf123456"\nfetch("/x", { headers: { Authorization: `Bearer ${t}` } })\n',
    }
    result, store, ctx = scan(make_transport(files=files))
    wire = json.dumps(result.to_wire())
    for leaked in ('ghp_abcdefghijklmnopqrstuvwxyz0123', 'zyxwvutsrqponmlk', 'AbCdEf123456'):
        assert leaked not in wire
    logs = json.dumps(store.logs(ctx.scan_id))
    assert 'ghp_abcdefghijklmnopqrstuvwxyz0123' not in logs


def test_error_messages_are_sanitised():
    error = GitHubError('failed https://user:hunter2hunter2@github.com/x?access_token=abc12345')
    assert 'hunter2hunter2' not in str(error) and 'abc12345' not in str(error)
    assert 'abc12345' not in sanitize_message('retry ?token=abc12345 later')
