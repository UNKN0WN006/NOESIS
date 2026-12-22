"""The single sanitiser for text that leaves the analysis pipeline.

Everything that is stored, logged, serialised or sent to an external analyser
passes through `redact`. Detection of credential-like literals (which produces
evidence) lives in the parsers; this module only removes values.
"""

from __future__ import annotations

import re

MASK = '***'

_IDENT_SPLIT_RE = re.compile(r'[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+')

_SECRET_WORDS = frozenset({'secret', 'password', 'passwd', 'pwd', 'passphrase', 'token', 'apikey', 'credential', 'credentials'})
_SECRET_PAIRS = frozenset({
    ('api', 'key'), ('private', 'key'), ('access', 'key'), ('secret', 'key'), ('signing', 'key'),
    ('encryption', 'key'), ('master', 'key'), ('client', 'secret'), ('auth', 'key'),
})
# Names that mention a credential but hold metadata about it.
_METADATA_WORDS = frozenset({
    'max', 'min', 'count', 'limit', 'num', 'length', 'len', 'type', 'name', 'field', 'header',
    'url', 'uri', 'endpoint', 'path', 'file', 'id', 'expires', 'expiry', 'ttl', 'prefix',
    'regex', 'pattern', 'label', 'placeholder', 'input', 'env', 'var', 'policy', 'hint',
    'reset', 'forgot', 'confirm', 'validator', 'strength', 'hash', 'hashed', 'salt', 'route',
    'tokens', 'tokenizer', 'csrf', 'xsrf', 'param', 'query', 'key', 'cookie', 'storage', 'column',
})


def identifier_words(name: str) -> list[str]:
    """Split `apiKey`, `API_KEY` and `api-key` into ['api', 'key']."""
    return [word.lower() for word in _IDENT_SPLIT_RE.findall(name)]


def is_secret_name(name: str) -> bool:
    words = identifier_words(name)
    if not words:
        return False
    hit = any(word in _SECRET_WORDS for word in words) or any(
        pair in _SECRET_PAIRS for pair in zip(words, words[1:])
    )
    if not hit:
        return False
    # `api_key` is a secret, `api_key_header` and `max_tokens` are not.
    tail = words[-1]
    return not (tail in _METADATA_WORDS and tail != 'key') and 'csrf' not in words and 'xsrf' not in words


_TOKEN_SHAPES: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r'-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|$)', re.S),
     '-----BEGIN PRIVATE KEY-----' + MASK),
    (re.compile(r'\b(gh[pousr]_)[A-Za-z0-9]{16,}'), r'\1' + MASK),
    (re.compile(r'\b(github_pat_)[A-Za-z0-9_]{16,}'), r'\1' + MASK),
    (re.compile(r'\b(AKIA|ASIA)[0-9A-Z]{16}\b'), r'\1' + MASK),
    (re.compile(r'\b(xox[abprs]-)[A-Za-z0-9-]{8,}'), r'\1' + MASK),
    (re.compile(r'\b((?:sk|pk|rk)_(?:live|test)_)[A-Za-z0-9]{8,}'), r'\1' + MASK),
    (re.compile(r'\b(sk-)[A-Za-z0-9_-]{16,}'), r'\1' + MASK),
    (re.compile(r'\b(AIza)[0-9A-Za-z_-]{30,}'), r'\1' + MASK),
    (re.compile(r'\beyJ[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{6,}\.[A-Za-z0-9_-]{4,}'), 'eyJ' + MASK),
    # Authorization header values, in code or in error messages.
    (re.compile(r'(?i)\b(bearer|basic|token)(\s+)(?!\*\*\*)[A-Za-z0-9._~+/=-]{8,}'), r'\1\2' + MASK),
    # user:password@ in URLs.
    (re.compile(r'(?i)\b([a-z][a-z0-9+.-]*://)[^/\s:@\'"]+:[^/\s@\'"]+@'), r'\1' + MASK + '@'),
    (re.compile(r'(?i)([?&](?:access_token|token|api_key|apikey|key|secret|password|sig|signature|client_secret)=)[^&\s#\'"]+'),
     r'\1' + MASK),
)

# NAME = "value", NAME: 'value', "NAME": "value". Group 4 is the value.
_ASSIGNMENT_RE = re.compile(
    r'''(?P<name>["']?[A-Za-z_$][\w$.-]*["']?)(?P<op>\s*(?::=|=>|[:=])\s*)(?P<q>["'`])(?P<value>(?:\\.|(?!(?P=q)).){4,}?)(?P=q)'''
)
# .env style: NAME=value without quotes.
_DOTENV_RE = re.compile(
    r'(?m)^(?P<lead>\s*(?:export\s+)?)(?P<name>[A-Z_][A-Z0-9_]*)(?P<op>\s*=\s*)'
    r'(?P<value>[^\s"\'#()\[\]{},;]{4,})(?=\s*(?:#|$))'
)


def _mask_assignment(match: re.Match[str]) -> str:
    name = match.group('name').strip('"\'')
    if not is_secret_name(name):
        return match.group(0)
    return f"{match.group('name')}{match.group('op')}{match.group('q')}{MASK}{match.group('q')}"


def _mask_dotenv(match: re.Match[str]) -> str:
    if not is_secret_name(match.group('name')):
        return match.group(0)
    return f"{match.group('lead')}{match.group('name')}{match.group('op')}{MASK}"


def redact(text: str) -> str:
    """Remove credential-like values. Idempotent: redact(redact(x)) == redact(x)."""
    if not text:
        return text
    for pattern, replacement in _TOKEN_SHAPES:
        text = pattern.sub(replacement, text)
    text = _ASSIGNMENT_RE.sub(_mask_assignment, text)
    text = _DOTENV_RE.sub(_mask_dotenv, text)
    return text


_WHITESPACE_RE = re.compile(r'\s+')


def sanitize_snippet(line: str, limit: int = 180) -> str:
    """Redact, collapse whitespace, then truncate.

    Truncation happens after redaction so a cut can never leave the head of a
    credential that the full-length patterns would have recognised.
    """
    compact = _WHITESPACE_RE.sub(' ', redact(line)).strip()
    if len(compact) <= limit:
        return compact
    return compact[: limit - 1] + '…'


def sanitize_message(message: str, limit: int = 2_000) -> str:
    """For log lines and error strings, which may embed URLs or headers."""
    cleaned = redact(message)
    return cleaned if len(cleaned) <= limit else cleaned[: limit - 1] + '…'


_PLACEHOLDER_MARKERS = (
    'changeme', 'change-me', 'change_me', 'your', 'example', 'placeholder', 'xxxx', 'dummy',
    'sample', 'todo', 'fixme', 'redacted', '***', 'replace', 'insert', '<', '>', '${', '{{', '%s',
)
# The first nine entries of _TOKEN_SHAPES are provider token formats; the rest
# are context patterns (headers, URLs) that do not identify a literal alone.
_PROVIDER_SHAPES = _TOKEN_SHAPES[:9]


def has_token_shape(value: str) -> bool:
    return any(pattern.search(value) for pattern, _ in _PROVIDER_SHAPES)


def looks_like_credential(value: str) -> bool:
    """Whether a literal assigned to a secret-like name plausibly is one.

    Rejects placeholders, paths, URLs, prose and low-entropy filler. This is a
    filter for evidence, not a guarantee: a real credential can look like a
    placeholder and the reverse.
    """
    stripped = value.strip()
    if has_token_shape(stripped):
        return True
    if len(stripped) < 8 or len(set(stripped)) < 5:
        return False
    lowered = stripped.lower()
    if any(marker in lowered for marker in _PLACEHOLDER_MARKERS):
        return False
    if stripped.startswith(('http://', 'https://', '/', './', '../', '~')):
        return False
    return len(stripped.split()) <= 2
