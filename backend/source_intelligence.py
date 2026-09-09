"""Small source-inspection helpers used by NOESIS.

The scanner is intentionally conservative. It records observable source
signals and resolved local imports; it does not claim full AST or call-graph
coverage.
"""

from __future__ import annotations

import posixpath
import re
from collections import deque
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


ROUTE_PATTERNS = [
    re.compile(r'@(?:\w+\.)?(?:app|router|bp)\.(get|post|put|patch|delete|options|head)\(\s*["\']([^"\']+)', re.I),
    re.compile(r'\b(?:app|router)\.(get|post|put|patch|delete|use)\(\s*["\'`]([^"\'`]+)', re.I),
    re.compile(r'\bpath\(\s*["\']([^"\']+)["\']', re.I),
]

AUTH_PATTERNS = [
    (re.compile(r'\b(?:jwt\.verify|verify_token|decode_token|bearer|authorization\b)', re.I), 'Token verification observed'),
    (re.compile(r'\b(?:login_required|require[_-]?auth|requires[_-]?auth|ensure[_-]?authenticated|is[_-]?authenticated|authenticated|current_user)\b', re.I), 'Authentication guard observed'),
    (re.compile(r'\b(?:session\[|request\.session|express-session|passport\.authenticate)\b', re.I), 'Session/auth middleware observed'),
    (re.compile(r'\bDepends\s*\(\s*(?:get_current_user|require_user|verify_user)', re.I), 'Dependency-based auth guard observed'),
]

VALIDATION_PATTERNS = [
    (re.compile(r'\b(?:BaseModel|Field\(|validator\(|field_validator\()', re.I), 'Schema/model validation observed'),
    (re.compile(r'\b(?:safeParse|\.parse\(|Joi\.|express-validator|validate\(|sanitize\(|escape\()', re.I), 'Input validation or sanitization observed'),
    (re.compile(r'\b(?:serializer\.is_valid|schema\.load|request\.validate)\b', re.I), 'Request validation observed'),
]

DATABASE_PATTERNS = [
    (re.compile(r'\b(?:cursor\.execute|\.execute\(|\.query\(|db\.session|session\.query|select\()', re.I), 'Database operation observed'),
    (re.compile(r'\b(?:prisma\.|mongoose\.|sequelize\.|typeorm|knex\()', re.I), 'Database client/ORM usage observed'),
    (re.compile(r'\b(?:SELECT|INSERT\s+INTO|UPDATE\s+\w+\s+SET|DELETE\s+FROM)\b', re.I), 'SQL statement observed'),
]

EXTERNAL_PATTERNS = [
    (re.compile(r'\b(?:requests|httpx)\.(?:get|post|put|patch|delete)\(', re.I), 'Outbound HTTP request observed'),
    (re.compile(r'\b(?:fetch\(|axios\.|urllib\.request|http\.Get\()', re.I), 'Outbound network call observed'),
]

CONFIG_PATTERNS = [
    (re.compile(r'\b(?:os\.getenv|os\.environ|process\.env|dotenv|load_dotenv)\b', re.I), 'Environment/config access observed'),
]

DANGEROUS_PATTERNS = [
    (re.compile(r'\beval\s*\(', re.I), 'Dynamic evaluation observed'),
    (re.compile(r'\bexec\s*\(', re.I), 'Dynamic execution observed'),
    (re.compile(r'\bos\.system\s*\(', re.I), 'Shell command execution observed'),
    (re.compile(r'\bsubprocess\.(?:run|Popen|call)\([^\n]*shell\s*=\s*True', re.I), 'Subprocess shell execution observed'),
    (re.compile(r'\bchild_process\.exec\s*\(', re.I), 'Child-process execution observed'),
    (re.compile(r'\bpickle\.loads?\s*\(', re.I), 'Python pickle deserialization observed'),
    (re.compile(r'\byaml\.load\s*\(', re.I), 'YAML load requires safe-loader review'),
    (re.compile(r'\bdangerouslySetInnerHTML\b|\.innerHTML\s*=', re.I), 'Raw HTML insertion observed'),
]

SECRET_RE = re.compile(
    r'(?i)\b(api[_-]?key|client[_-]?secret|secret|access[_-]?token|password|passwd|private[_-]?key)\b\s*[:=]\s*(["\'])([^"\']{6,})\2'
)

PY_IMPORT_RE = re.compile(r'^\s*(?:from\s+([.\w]+)\s+import|import\s+([\w.]+))')
JS_IMPORT_RE = re.compile(r'\bfrom\s+["\']([^"\']+)["\']|\brequire\(\s*["\']([^"\']+)["\']\s*\)|^\s*import\s+["\']([^"\']+)["\']')


def inspect_sources(repo: Dict[str, Any]) -> Dict[str, Any]:
    """Inspect fetched source documents and return bounded source evidence."""
    documents = repo.get('source_documents', []) or []
    known_paths = {item.get('path', '') for item in repo.get('files', [])}
    profiles: Dict[str, Dict[str, Any]] = {}
    evidence: List[Dict[str, Any]] = []
    import_edges: Set[Tuple[str, str]] = set()

    for doc in documents:
        path = doc.get('path', '')
        content = doc.get('content', '')
        if not path or not isinstance(content, str):
            continue

        profile = _inspect_file(path, content, known_paths)
        profiles[path] = profile
        evidence.extend(profile['evidence'])
        for target in profile['resolved_imports']:
            import_edges.add((path, target))

    attack_paths = _build_attack_paths(repo, profiles, import_edges)
    return {
        'profiles': profiles,
        'evidence': evidence[:220],
        'import_edges': sorted(import_edges),
        'attack_paths': attack_paths[:20],
        'files_analyzed': len(profiles),
        'bytes_analyzed': sum(int(doc.get('analyzed_bytes') or len(doc.get('content', '').encode('utf-8', errors='ignore'))) for doc in documents),
        'lines_analyzed': sum(profile['exact_loc'] for profile in profiles.values()),
    }


def _inspect_file(path: str, content: str, known_paths: Set[str]) -> Dict[str, Any]:
    evidence: List[Dict[str, Any]] = []
    routes: List[Dict[str, Any]] = []
    imports: List[str] = []
    resolved: Set[str] = set()
    category_hits: Dict[str, int] = {}

    lines = content.splitlines()
    for number, raw in enumerate(lines, 1):
        line = raw.strip()
        if not line or line.startswith(('#', '//', '*')):
            continue

        for method, route in _route_matches(line, path):
            routes.append({'method': method, 'route': route, 'line': number})
            _add_evidence(evidence, category_hits, path, number, 'route', f'{method} route observed', raw, 'low', 'high')

        declaration = line.startswith(('import ', 'from ')) or bool(re.match(r'^import\s.+\sfrom\s', line))
        if not declaration:
            for regex, title in AUTH_PATTERNS:
                if regex.search(line):
                    _add_evidence(evidence, category_hits, path, number, 'auth', title, raw, 'low', 'high')

            for regex, title in VALIDATION_PATTERNS:
                if regex.search(line):
                    _add_evidence(evidence, category_hits, path, number, 'validation', title, raw, 'low', 'medium')

        for regex, title in DATABASE_PATTERNS:
            if regex.search(line):
                _add_evidence(evidence, category_hits, path, number, 'database', title, raw, 'medium', 'medium')

        for regex, title in EXTERNAL_PATTERNS:
            if regex.search(line):
                _add_evidence(evidence, category_hits, path, number, 'external', title, raw, 'medium', 'medium')

        for regex, title in CONFIG_PATTERNS:
            if regex.search(line):
                _add_evidence(evidence, category_hits, path, number, 'config', title, raw, 'low', 'high')

        for regex, title in DANGEROUS_PATTERNS:
            if regex.search(line):
                _add_evidence(evidence, category_hits, path, number, 'dangerous', title, raw, 'high', 'high')

        secret = SECRET_RE.search(line)
        if secret and not _looks_like_env_lookup(line):
            redacted = line[:secret.start(3)] + '***' + line[secret.end(3):]
            _add_evidence(evidence, category_hits, path, number, 'secret', 'Hard-coded credential-like value observed', redacted, 'critical', 'high')

        for name in _imports_from_line(path, raw):
            imports.append(name)
            target = _resolve_import(path, name, known_paths)
            if target:
                resolved.add(target)

    return {
        'path': path,
        'exact_loc': len(lines),
        'imports': sorted(set(imports)),
        'resolved_imports': sorted(resolved),
        'routes': routes[:20],
        'evidence': evidence[:24],
        'categories': {item['category'] for item in evidence},
        'auth_observed': any(item['category'] == 'auth' for item in evidence),
        'validation_observed': any(item['category'] == 'validation' for item in evidence),
        'database_observed': any(item['category'] == 'database' for item in evidence),
        'external_observed': any(item['category'] == 'external' for item in evidence),
        'dangerous_observed': any(item['category'] == 'dangerous' for item in evidence),
        'secret_observed': any(item['category'] == 'secret' for item in evidence),
    }


def _route_matches(line: str, path: str) -> Iterable[Tuple[str, str]]:
    seen = set()
    for index, regex in enumerate(ROUTE_PATTERNS):
        match = regex.search(line)
        if not match:
            continue
        item = (match.group(1).upper(), match.group(2)) if index < 2 else ('ROUTE', match.group(1))
        if item not in seen:
            seen.add(item)
            yield item

    if path.lower().endswith(('route.ts', 'route.js')):
        method = re.search(r'\bexport\s+(?:async\s+)?function\s+(GET|POST|PUT|PATCH|DELETE)\b', line)
        if method:
            yield method.group(1).upper(), _route_from_next_path(path)


def _add_evidence(
    evidence: List[Dict[str, Any]],
    hits: Dict[str, int],
    path: str,
    line: int,
    category: str,
    title: str,
    raw: str,
    severity: str,
    confidence: str,
):
    if hits.get(category, 0) >= 5:
        return
    hits[category] = hits.get(category, 0) + 1
    evidence.append({
        'path': path,
        'line': line,
        'category': category,
        'title': title,
        'evidence': _compact(raw),
        'severity': severity,
        'confidence': confidence,
    })


def _compact(line: str, limit: int = 170) -> str:
    line = re.sub(r'\s+', ' ', line.strip())
    return line if len(line) <= limit else line[: limit - 1] + '…'


def _looks_like_env_lookup(line: str) -> bool:
    lower = line.lower()
    return any(token in lower for token in ('getenv(', 'os.environ', 'process.env', 'secretmanager', 'vault'))


def _imports_from_line(path: str, line: str) -> List[str]:
    lower = path.lower()
    if lower.endswith('.py'):
        match = PY_IMPORT_RE.search(line)
        if not match:
            return []
        return [match.group(1) or match.group(2)]

    if lower.endswith(('.js', '.jsx', '.ts', '.tsx')):
        match = JS_IMPORT_RE.search(line)
        if not match:
            return []
        return [next(group for group in match.groups() if group)]

    return []


def _resolve_import(source: str, name: str, known_paths: Set[str]) -> Optional[str]:
    if source.lower().endswith('.py'):
        return _resolve_python(source, name, known_paths)
    if source.lower().endswith(('.js', '.jsx', '.ts', '.tsx')):
        return _resolve_js(source, name, known_paths)
    return None


def _resolve_python(source: str, name: str, known_paths: Set[str]) -> Optional[str]:
    if not name:
        return None

    if name.startswith('.'):
        dots = len(name) - len(name.lstrip('.'))
        tail = name[dots:].replace('.', '/')
        base = posixpath.dirname(source)
        for _ in range(max(dots - 1, 0)):
            base = posixpath.dirname(base)
        stem = posixpath.normpath(posixpath.join(base, tail)) if tail else base
    else:
        stem = name.replace('.', '/')

    candidates = [f'{stem}.py', f'{stem}/__init__.py']
    return next((candidate for candidate in candidates if candidate in known_paths), None)


def _resolve_js(source: str, name: str, known_paths: Set[str]) -> Optional[str]:
    if not name.startswith('.'):
        return None

    stem = posixpath.normpath(posixpath.join(posixpath.dirname(source), name))
    candidates = [stem]
    candidates += [f'{stem}{ext}' for ext in ('.ts', '.tsx', '.js', '.jsx')]
    candidates += [f'{stem}/index{ext}' for ext in ('.ts', '.tsx', '.js', '.jsx')]
    return next((candidate for candidate in candidates if candidate in known_paths), None)


def _route_from_next_path(path: str) -> str:
    clean = path.replace('src/app/', '').replace('app/', '')
    clean = re.sub(r'/route\.(?:ts|js)$', '', clean, flags=re.I)
    clean = re.sub(r'\([^)]*\)/?', '', clean)
    return '/' + clean.strip('/')


def _build_attack_paths(
    repo: Dict[str, Any],
    profiles: Dict[str, Dict[str, Any]],
    import_edges: Set[Tuple[str, str]],
) -> List[Dict[str, Any]]:
    adjacency: Dict[str, List[str]] = {}
    for source, target in import_edges:
        adjacency.setdefault(source, []).append(target)

    entries = []
    candidate_set = set(repo.get('entry_point_candidates', []))
    for path, profile in profiles.items():
        if profile['routes'] or path in candidate_set:
            entries.append(path)

    paths: List[Dict[str, Any]] = []
    for entry in entries[:20]:
        profile = profiles[entry]
        route_info = profile['routes'][0] if profile['routes'] else {}
        chain, sink_type = _find_sensitive_sink(entry, profiles, adjacency)
        score = 24
        if not profile['auth_observed']:
            score += 16
        if not profile['validation_observed']:
            score += 16
        if sink_type == 'database':
            score += 18
        elif sink_type == 'external':
            score += 13
        elif sink_type == 'dangerous':
            score += 28
        if any(profiles.get(step, {}).get('secret_observed') for step in chain):
            score += 15
        score = min(score, 95)

        rationale = []
        rationale.append('source route/entry inspected' if profile['routes'] else 'entry candidate source inspected')
        rationale.append('auth signal observed' if profile['auth_observed'] else 'auth signal not observed in the inspected entry file')
        rationale.append('validation signal observed' if profile['validation_observed'] else 'validation signal not observed in the inspected entry file')
        if sink_type and len(chain) > 1:
            rationale.append(f'{sink_type} sink reachable through resolved local imports')
        elif sink_type:
            rationale.append(f'{sink_type} sink observed in the inspected entry file')

        paths.append({
            'entry_file': entry,
            'route': route_info.get('route'),
            'method': route_info.get('method'),
            'steps': chain,
            'sink': chain[-1] if sink_type and chain else None,
            'sink_type': sink_type,
            'auth_observed': profile['auth_observed'],
            'validation_observed': profile['validation_observed'],
            'risk_score': score,
            'severity': _severity(score),
            'confidence': 'high' if profile['routes'] and (sink_type or len(chain) > 1) else 'medium',
            'rationale': '; '.join(rationale) + '.',
        })

    return sorted(paths, key=lambda item: item['risk_score'], reverse=True)


def _find_sensitive_sink(
    start: str,
    profiles: Dict[str, Dict[str, Any]],
    adjacency: Dict[str, List[str]],
) -> Tuple[List[str], Optional[str]]:
    queue = deque([(start, [start], 0)])
    seen = {start}

    start_profile = profiles.get(start, {})
    while queue:
        node, path, depth = queue.popleft()
        profile = profiles.get(node, {})
        if node != start:
            if profile.get('dangerous_observed'):
                return path, 'dangerous'
            if profile.get('database_observed'):
                return path, 'database'
            if profile.get('external_observed'):
                return path, 'external'
        elif profile.get('dangerous_observed'):
            return path, 'dangerous'

        if depth >= 3:
            continue
        for target in adjacency.get(node, []):
            if target in seen:
                continue
            seen.add(target)
            queue.append((target, path + [target], depth + 1))

    if start_profile.get('database_observed'):
        return [start], 'database'
    if start_profile.get('external_observed'):
        return [start], 'external'
    return [start], None


def _severity(score: int) -> str:
    if score >= 80:
        return 'critical'
    if score >= 60:
        return 'high'
    if score >= 40:
        return 'medium'
    return 'low'
