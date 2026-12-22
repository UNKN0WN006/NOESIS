"""Line-pattern scanner for languages without a parser, and the fallback when
a parser rejects a file.

Findings from this module are labelled `method="pattern"` and carry lower
confidence. String literal contents and comments are blanked before the
behavioural patterns run, so `"eval(x)"` inside a string is not reported.
"""

from __future__ import annotations

import re

from ..evidence.redact import is_secret_name, looks_like_credential
from .base import ImportRef, ParseResult, RouteDecl, SignalSink

_HASH_COMMENT_LANGUAGES = {'Python', 'Ruby', 'Shell'}

ROUTE_PATTERNS = (
    (re.compile(r'\bhttp\.HandleFunc\(\s*"([^"]+)"'), 'ANY'),
    (re.compile(r'\.(GET|POST|PUT|PATCH|DELETE)\(\s*"([^"]+)"'), None),
    (re.compile(r'@(Get|Post|Put|Patch|Delete|Request)Mapping\(\s*(?:value\s*=\s*)?"([^"]*)"'), None),
    (re.compile(r'\bRoute::(get|post|put|patch|delete|any)\(\s*[\'"]([^\'"]+)'), None),
    (re.compile(r'@(?:\w+\.)?(?:app|router|bp|blueprint)\.(get|post|put|patch|delete|route)\(\s*[\'"]([^\'"]+)'), None),
    (re.compile(r'\b(?:app|router)\.(get|post|put|patch|delete)\(\s*[\'"`]([^\'"`]+)'), None),
)

RULES: tuple[tuple[str, re.Pattern[str], str, str, str], ...] = (
    # category, pattern, title, severity, rule id
    ('auth', re.compile(r'@(PreAuthorize|Secured|RolesAllowed)\b|\bbefore_action\s+:authenticate|\b(?:login_required|requires_auth|jwt\.(?:verify|decode)|authenticate\()'), 'Authentication construct', 'low', 'pattern.auth'),
    ('validation', re.compile(r'@(Valid|Validated|NotNull|NotBlank)\b|\bvalidate\(|\bsanitize\w*\(|\bfilter_var\('), 'Validation construct', 'low', 'pattern.validation'),
    ('database', re.compile(r'\b(?:executeQuery|executeUpdate|createStatement|\.Query|\.QueryRow|\.Exec|mysqli_query|pg_query|cursor\.execute|\.execute|ActiveRecord::Base\.connection)\s*\('), 'Database call', 'medium', 'pattern.db'),
    ('external', re.compile(r'\b(?:http\.(?:Get|Post|NewRequest)|HttpClient|RestTemplate|WebClient|curl_exec|file_get_contents\(\s*[\'"]https?|Net::HTTP|requests\.(?:get|post|put|delete)|reqwest::)'), 'Outbound network call', 'medium', 'pattern.http'),
    ('config', re.compile(r'\b(?:os\.Getenv|System\.getenv|getenv|env::var|os\.environ|os\.getenv|ENV\[|process\.env)\b'), 'Configuration read', 'low', 'pattern.config'),
    ('dangerous', re.compile(r'\bRuntime\.getRuntime\(\)\.exec\(|\b(?:shell_exec|passthru|proc_open|popen|system)\s*\(|\bos\.system\('), 'Shell command execution', 'high', 'pattern.shell'),
    ('dangerous', re.compile(r'\bexec\.Command\(|\bProcessBuilder\b|\bCommand::new\('), 'Process execution', 'medium', 'pattern.process'),
    ('dangerous', re.compile(r'(?<![\w.])eval\s*\(|(?<![\w.])exec\s*\('), 'Dynamic evaluation', 'high', 'pattern.eval'),
    ('dangerous', re.compile(r'\bunserialize\(|\bObjectInputStream\b|\bMarshal\.load\b|\bpickle\.loads?\(|\byaml\.load\('), 'Unsafe deserialisation', 'high', 'pattern.deserialize'),
)

_SQL_CONCAT_RE = re.compile(r'(?i)["\'](?:\s*)(?:select|insert\s+into|update|delete\s+from)\b[^"\']*["\']\s*(?:\+|\.|%)')
_ASSIGNMENT_RE = re.compile(r'''(["']?)([A-Za-z_$][\w$]*)\1\s*(?::=|=>|[:=])\s*(["'`])([^"'`]{8,200})\3''')
_GO_IMPORT_RE = re.compile(r'^\s*(?:import\s+)?(?:[\w.]+\s+)?"([^"]+)"\s*$')
_JAVA_IMPORT_RE = re.compile(r'^\s*import\s+(?:static\s+)?([\w.]+(?:\.\*)?)\s*;')
_PY_IMPORT_RE = re.compile(r'^\s*(?:from\s+(\.*[\w.]*)\s+import\s+([\w*, ()]+)|import\s+([\w.]+))')


def _blank_code(lines: list[str], hash_comments: bool) -> list[str]:
    """Replace string contents and comments with spaces, keeping columns."""
    out: list[str] = []
    in_block = False
    for line in lines:
        chars = list(line)
        index = 0
        quote: str | None = None
        while index < len(chars):
            char = chars[index]
            nxt = chars[index + 1] if index + 1 < len(chars) else ''
            if in_block:
                if char == '*' and nxt == '/':
                    chars[index] = chars[index + 1] = ' '
                    in_block = False
                    index += 2
                    continue
                chars[index] = ' '
            elif quote:
                if char == '\\':
                    chars[index] = ' '
                    if index + 1 < len(chars):
                        chars[index + 1] = ' '
                    index += 2
                    continue
                if char == quote:
                    quote = None
                else:
                    chars[index] = ' '
            elif char in ('"', "'", '`'):
                quote = char
            elif (char == '/' and nxt == '/') or (hash_comments and char == '#'):
                chars[index:] = [' '] * (len(chars) - index)
                break
            elif char == '/' and nxt == '*':
                in_block = True
                chars[index] = chars[index + 1] = ' '
                index += 2
                continue
            index += 1
        out.append(''.join(chars))
    return out


def scan_patterns(content: str, language: str) -> ParseResult:
    lines = content.splitlines()
    code = _blank_code(lines, language in _HASH_COMMENT_LANGUAGES)
    sink = SignalSink(lines, 'pattern')
    imports: list[ImportRef] = []
    routes: list[RouteDecl] = []
    in_go_import_block = False

    for number, (raw, stripped) in enumerate(zip(lines, code), start=1):
        if not raw.strip():
            continue
        for pattern, fixed_method in ROUTE_PATTERNS:
            match = pattern.search(raw)
            if match and match.start() < len(stripped) and stripped[match.start()] not in (' ',):
                if fixed_method:
                    method, path = fixed_method, match.group(1)
                else:
                    method, path = match.group(1).upper(), match.group(2)
                    method = 'ANY' if method in ('REQUEST', 'ROUTE') else method
                routes.append(RouteDecl(method, path, number))
                sink.add('route', f'{method} {path}', number, 'low', 'medium', 'pattern.route')
                break
        for category, pattern, title, severity, rule in RULES:
            if pattern.search(stripped):
                sink.add(category, title, number, severity, 'low' if category in ('auth', 'validation') else 'medium', rule)
        if _SQL_CONCAT_RE.search(raw):
            sink.add('database', 'SQL text assembled by concatenation or formatting', number, 'high', 'medium', 'pattern.sql-concat')
        for match in _ASSIGNMENT_RE.finditer(raw):
            if is_secret_name(match.group(2)) and looks_like_credential(match.group(4)):
                sink.add('secret', f'Credential-like literal assigned to {match.group(2)}', number, 'critical', 'medium', 'pattern.secret-literal')

        if language == 'Go':
            if stripped.strip().startswith('import ('):
                in_go_import_block = True
                continue
            if in_go_import_block and stripped.strip() == ')':
                in_go_import_block = False
                continue
            if in_go_import_block or raw.strip().startswith('import '):
                match = _GO_IMPORT_RE.match(raw)
                if match:
                    imports.append(ImportRef(match.group(1), number, 'static'))
        elif language in ('Java', 'Kotlin', 'Scala'):
            match = _JAVA_IMPORT_RE.match(raw)
            if match:
                imports.append(ImportRef(match.group(1), number, 'static'))
        elif language == 'Python':
            match = _PY_IMPORT_RE.match(stripped)
            if match:
                if match.group(3):
                    imports.append(ImportRef(match.group(3), number, 'static'))
                else:
                    names = tuple(n.strip() for n in match.group(2).strip('() ').split(',') if n.strip())
                    imports.append(ImportRef(match.group(1), number, 'from', names))

    return ParseResult(
        language=language,
        parser='pattern',
        line_count=len(lines),
        imports=imports,
        routes=routes,
        signals=sorted(sink.signals, key=lambda s: (s.line, s.category, s.rule)),
        signals_dropped=sink.dropped,
    )
