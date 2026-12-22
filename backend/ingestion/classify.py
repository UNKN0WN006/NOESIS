"""Path-level classification: language, ignore rules, architectural role.

All rules compare whole path segments or identifier words. Substring matching
was the v0.3 approach and misclassified `layout/` as `out/`, `feedback` as a
database module and `guide` as UI.
"""

from __future__ import annotations

import posixpath
import re
from functools import lru_cache

LANGUAGE_BY_EXTENSION = {
    '.py': 'Python', '.pyi': 'Python',
    '.js': 'JavaScript', '.jsx': 'JavaScript', '.mjs': 'JavaScript', '.cjs': 'JavaScript',
    '.ts': 'TypeScript', '.tsx': 'TypeScript', '.mts': 'TypeScript', '.cts': 'TypeScript',
    '.java': 'Java', '.kt': 'Kotlin', '.go': 'Go', '.rs': 'Rust', '.c': 'C', '.h': 'C',
    '.cpp': 'C++', '.cc': 'C++', '.hpp': 'C++', '.cs': 'C#', '.php': 'PHP', '.rb': 'Ruby',
    '.swift': 'Swift', '.scala': 'Scala', '.sql': 'SQL', '.sh': 'Shell',
}

# Languages with a syntax-aware parser. Everything else in
# LANGUAGE_BY_EXTENSION gets the line-pattern scanner only.
PARSED_LANGUAGES = frozenset({'Python', 'JavaScript', 'TypeScript'})

# Directory names that hold generated, vendored or dependency content.
IGNORED_DIRECTORIES = frozenset({
    '.git', '.hg', '.svn', 'node_modules', 'bower_components', 'vendor', 'third_party',
    '.next', '.nuxt', '.turbo', '.svelte-kit', '.parcel-cache', '.cache', 'dist', 'build', 'out',
    'coverage', '.nyc_output', '__pycache__', '.venv', 'venv', '.tox', '.mypy_cache',
    '.pytest_cache', 'site-packages', 'target', 'Pods', '.gradle', '.idea', '.vscode',
})

BINARY_EXTENSIONS = frozenset({
    '.png', '.jpg', '.jpeg', '.gif', '.webp', '.ico', '.bmp', '.tiff', '.pdf', '.zip', '.gz',
    '.tgz', '.bz2', '.xz', '.7z', '.rar', '.jar', '.war', '.class', '.so', '.dll', '.dylib',
    '.exe', '.bin', '.o', '.a', '.woff', '.woff2', '.ttf', '.otf', '.eot', '.mp3', '.mp4',
    '.mov', '.avi', '.webm', '.wav', '.ogg', '.psd', '.sqlite', '.db', '.pyc', '.wasm',
})

GENERATED_SUFFIXES = ('.min.js', '.min.css', '.bundle.js', '.map', '_pb2.py', '_pb2_grpc.py', '.pb.go', '.d.ts', '.lock')
LOCK_FILES = frozenset({'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml', 'poetry.lock', 'Cargo.lock', 'Gemfile.lock', 'composer.lock', 'go.sum'})

# Small configuration files that change how imports resolve.
RESOLUTION_CONFIG_FILES = frozenset({'tsconfig.json', 'jsconfig.json'})

ROLE_WORDS: dict[str, frozenset[str]] = {
    'auth': frozenset({'auth', 'authn', 'authz', 'security', 'permission', 'permissions', 'acl', 'oauth', 'jwt', 'session', 'sessions', 'login', 'rbac', 'identity', 'iam'}),
    'admin': frozenset({'admin', 'administration', 'backoffice', 'staff', 'superuser'}),
    'api': frozenset({'api', 'apis', 'route', 'routes', 'router', 'routers', 'handler', 'handlers', 'endpoint', 'endpoints', 'controller', 'controllers', 'views', 'resolvers', 'graphql', 'rpc'}),
    'database': frozenset({'db', 'database', 'models', 'model', 'migrations', 'migration', 'schema', 'schemas', 'repository', 'repositories', 'dao', 'orm', 'prisma', 'sql', 'queries', 'query', 'entities', 'entity', 'store'}),
    'external': frozenset({'integration', 'integrations', 'webhook', 'webhooks', 'plugin', 'plugins', 'external', 'client', 'clients', 'sdk', 'gateway', 'adapters', 'providers'}),
    'ui': frozenset({'ui', 'components', 'component', 'pages', 'page', 'templates', 'template', 'frontend', 'web', 'client', 'app', 'layouts', 'layout', 'styles', 'hooks', 'widgets', 'screens'}),
    'tests': frozenset({'test', 'tests', 'spec', 'specs', '__tests__', 'e2e', 'fixtures', 'testing'}),
    'config': frozenset({'config', 'configs', 'settings', 'conf', 'env'}),
}
# First matching role wins. Tests come first so `tests/auth/test_login.py`
# is a test, not an auth module.
ROLE_PRIORITY = ('tests', 'admin', 'auth', 'api', 'database', 'external', 'config', 'ui')

SENSITIVE_WORDS = frozenset({
    'secret', 'secrets', 'credential', 'credentials', 'token', 'tokens', 'key', 'keys', 'crypto',
    'encrypt', 'decrypt', 'password', 'passwords', 'auth', 'jwt', 'oauth', 'permission',
    'permissions', 'acl', 'admin', 'payment', 'payments', 'billing', 'upload', 'uploads', 'exec',
    'shell', 'deserialize', 'pickle', 'sql', 'raw', 'env', 'settings', 'config',
})

ENTRY_BASENAMES = frozenset({
    'main.py', 'app.py', 'server.py', 'wsgi.py', 'asgi.py', 'manage.py', 'urls.py', 'views.py',
    'server.js', 'server.ts', 'app.js', 'app.ts', 'main.go', 'main.rs',
    'route.ts', 'route.js', 'middleware.ts', 'middleware.js',
})
ENTRY_DIRECTORIES = frozenset({'api', 'routes', 'routers', 'handlers', 'controllers', 'endpoints', 'views'})

_WORD_RE = re.compile(r'[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+')


def extension(path: str) -> str:
    base = posixpath.basename(path).lower()
    for suffix in ('.d.ts',):
        if base.endswith(suffix):
            return suffix
    return posixpath.splitext(base)[1]


def language_of(path: str) -> str | None:
    return LANGUAGE_BY_EXTENSION.get(extension(path))


def is_source(path: str) -> bool:
    return language_of(path) is not None and not is_generated(path)


def is_generated(path: str) -> bool:
    base = posixpath.basename(path)
    lower = base.lower()
    return base in LOCK_FILES or lower.endswith(GENERATED_SUFFIXES)


def is_ignored(path: str) -> bool:
    """True for paths excluded from the report entirely."""
    segments = path.split('/')
    if any(segment in IGNORED_DIRECTORIES for segment in segments[:-1]):
        return True
    return extension(path) in BINARY_EXTENSIONS


@lru_cache(maxsize=65_536)
def path_words(path: str) -> frozenset[str]:
    """Lower-cased identifier words of every segment, extension removed."""
    stem = posixpath.splitext(path)[0]
    words: set[str] = set()
    for segment in stem.split('/'):
        words.add(segment.lower())
        for part in re.split(r'[^A-Za-z0-9]+', segment):
            if part:
                words.add(part.lower())
                words.update(word.lower() for word in _WORD_RE.findall(part))
    return frozenset(words)


def role_of(path: str) -> str:
    words = path_words(path)
    for role in ROLE_PRIORITY:
        if words & ROLE_WORDS[role]:
            return role
    return 'core'


def is_sensitive_path(path: str) -> bool:
    return bool(path_words(path) & SENSITIVE_WORDS)


def is_entry_candidate(path: str) -> bool:
    if not is_source(path) or role_of(path) == 'tests':
        return False
    base = posixpath.basename(path).lower()
    if base in ENTRY_BASENAMES:
        return True
    directories = {segment.lower() for segment in path.split('/')[:-1]}
    # `src/api/client.ts` calls an API; it does not serve one.
    if directories & ENTRY_DIRECTORIES and 'client' not in path_words(path):
        return True
    # Next.js pages router API handlers.
    return '/pages/api/' in f'/{path}'
