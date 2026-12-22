import random

from backend.analysis.indexing.search import Document, SearchIndex
from backend.analysis.parsers.base import ImportRef
from backend.analysis.resolve import Resolver, alias_config, parse_jsonc
from backend.config import SourceBudget
from backend.ingestion.selection import select_sources


def targets(resolutions):
    return [(r.target, r.resolution) for r in resolutions]


PY_FILES = [
    'backend/__init__.py', 'backend/api/__init__.py', 'backend/api/app.py', 'backend/api/deps.py',
    'backend/core/__init__.py', 'backend/core/db.py', 'backend/core/models.py', 'backend/logging.py', 'tools/core/db.py',
]


def test_python_relative_imports():
    resolver = Resolver(PY_FILES)
    assert targets(resolver.resolve_python('backend/api/app.py', ImportRef('.', 1, 'from', ('deps',)))) == [('backend/api/deps.py', 'exact')]
    assert targets(resolver.resolve_python('backend/api/app.py', ImportRef('..core.db', 1, 'from', ('get',)))) == [('backend/core/db.py', 'exact')]
    assert targets(resolver.resolve_python('backend/api/app.py', ImportRef('..core', 1, 'from', ('db', 'models')))) == [
        ('backend/core/db.py', 'exact'), ('backend/core/models.py', 'exact')]
    assert targets(resolver.resolve_python('backend/api/app.py', ImportRef('..core', 1, 'from', ('Thing',)))) == [('backend/core/__init__.py', 'exact')]
    assert targets(resolver.resolve_python('backend/api/app.py', ImportRef('.missing', 1, 'from', ('x',)))) == [(None, 'unresolved')]


def test_python_absolute_imports_prefer_nearest_suffix_and_respect_stdlib():
    resolver = Resolver(PY_FILES)
    assert targets(resolver.resolve_python('backend/api/app.py', ImportRef('backend.core.db', 1, 'static'))) == [('backend/core/db.py', 'exact')]
    # Run from backend/: `core.db` is ambiguous; the candidate sharing the importer's tree wins.
    assert targets(resolver.resolve_python('backend/api/app.py', ImportRef('core.db', 1, 'static'))) == [('backend/core/db.py', 'suffix')]
    assert targets(resolver.resolve_python('tools/run.py', ImportRef('core.db', 1, 'static'))) == [('tools/core/db.py', 'suffix')]
    # A local logging.py does not capture the standard library.
    assert targets(resolver.resolve_python('backend/api/app.py', ImportRef('logging', 1, 'static'))) == [(None, 'stdlib')]
    assert resolver.resolve_python('backend/api/app.py', ImportRef('fastapi', 1, 'from', ('Depends',)))[0].external == 'fastapi'


TSCONFIG = '''{
  // comment
  "compilerOptions": {
    "baseUrl": ".",
    "paths": { "@/*": ["src/*"], "~lib": ["src/lib/index.ts"], },
  },
}'''
JS_FILES = ['web/src/App.tsx', 'web/src/lib/index.ts', 'web/src/lib/format.ts', 'web/src/api/client.ts', 'web/src/util.ts', 'web/tsconfig.json']


def test_jsonc_and_alias_resolution():
    assert parse_jsonc('{"a": "// not a comment", /* x */ "b": [1, 2,],}') == {'a': '// not a comment', 'b': [1, 2]}
    config = alias_config('web/tsconfig.json', TSCONFIG)
    resolver = Resolver(JS_FILES, [config])
    assert targets(resolver.resolve_js('web/src/App.tsx', ImportRef('@/api/client', 1, 'static'))) == [('web/src/api/client.ts', 'alias')]
    assert targets(resolver.resolve_js('web/src/App.tsx', ImportRef('~lib', 1, 'static'))) == [('web/src/lib/index.ts', 'alias')]
    assert targets(resolver.resolve_js('web/src/App.tsx', ImportRef('./lib', 1, 'static'))) == [('web/src/lib/index.ts', 'exact')]
    assert targets(resolver.resolve_js('web/src/api/client.ts', ImportRef('../util.js', 1, 'static'))) == [('web/src/util.ts', 'exact')]
    assert targets(resolver.resolve_js('web/src/App.tsx', ImportRef('../../../etc', 1, 'static'))) == [(None, 'unresolved')]
    assert resolver.resolve_js('web/src/App.tsx', ImportRef('@tanstack/query/core', 1, 'static'))[0].external == '@tanstack/query'
    assert resolver.resolve_js('web/src/App.tsx', ImportRef('node:fs', 1, 'static'))[0].resolution == 'stdlib'


def test_search_prefix_filters_and_determinism():
    documents = [
        Document('symbol', 'api/auth.py', 3, 'decode_token', 'function', 'Python', ''),
        Document('symbol', 'api/auth.py', 7, 'authenticate', 'function', 'Python', ''),
        Document('file', 'api/auth.py', 0, 'auth.py', 'auth', 'Python', ''),
        Document('symbol', 'x/y.ts', 1, 'getUserById', 'function', 'TypeScript', ''),
        Document('evidence', 'x/y.ts', 9, 'fetch() request', 'external', 'TypeScript', 'external'),
    ]
    index = SearchIndex(documents)
    assert [i['title'] for i in index.search('auth')['items']] == ['auth.py', 'authenticate', 'decode_token']
    assert [i['title'] for i in index.search('getus')['items']] == ['getUserById']
    assert [i['title'] for i in index.search('user id')['items']] == ['getUserById']
    assert [i['kind'] for i in index.search('cat:external')['items']] == ['evidence']
    assert index.search('lang:python kind:symbol')['total'] == 2
    assert index.search('path:x/ get')['total'] == 1
    assert index.search('')['total'] == 0 and index.search('zzz')['total'] == 0
    shuffled = documents[:]
    random.Random(4).shuffle(shuffled)
    assert SearchIndex(shuffled).search('a')['items'] == index.search('a')['items']
    assert index.linear_search('auth') == [0, 1, 3]  # documents are ordered symbol, route, file, evidence


def entry(path, size=1_000, sha=None):
    return {'path': path, 'size': size, 'sha': sha or f'{abs(hash(path)):040x}'[:40]}


def test_selection_respects_budget_priority_and_duplicates():
    entries = [entry(f'migrations/{i:03d}.py') for i in range(30)]
    entries += [entry('api/routes/users.py'), entry('auth/jwt.py'), entry('core/util.py', 90_000), entry('README.md'),
                entry('huge/blob.py', 900_000), entry('copy/jwt.py', sha=entries[0]['sha']), entry('web/types.d.ts')]
    budget = SourceBudget(max_files=6, max_bytes=50_000, max_file_bytes=200_000)
    selection = select_sources(entries, budget)
    picked = [c.path for c in selection.fetch]
    assert len(picked) <= 6 and selection.fetch_bytes <= 50_000
    assert 'api/routes/users.py' in picked and 'auth/jwt.py' in picked
    assert 'core/util.py' not in picked  # 90 KB does not fit the byte budget
    assert selection.skipped_oversize == 1 and 'huge/blob.py' not in picked
    assert sum(p.startswith('migrations/') for p in picked) < 6  # diminishing value per directory
    assert selection.duplicates >= 0 and len({c.path for c in selection.fetch}) == len(selection.fetch)
    small = SourceBudget(max_files=60, max_bytes=2_000_000, max_file_bytes=50_000)
    assert select_sources(entries, small).skipped_oversize == 2


def test_selection_is_order_independent_and_cache_neutral():
    entries = [entry(f'pkg{i % 4}/mod{i}.py', 500 + i) for i in range(40)]
    budget = SourceBudget(max_files=10, max_bytes=100_000, max_file_bytes=10_000)
    baseline = select_sources(entries, budget)
    shuffled = entries[:]
    random.Random(9).shuffle(shuffled)
    assert [c.path for c in select_sources(shuffled, budget).fetch] == [c.path for c in baseline.fetch]
    cached = {(c.sha, c.language) for c in baseline.fetch[:4]}
    warm = select_sources(entries, budget, cached)
    assert sorted(c.path for c in warm.fetch + warm.cached) == [c.path for c in baseline.fetch]
    assert len(warm.cached) == 4


def test_duplicate_blobs_are_fetched_once():
    entries = [entry('a/x.py', sha='1' * 40), entry('b/x.py', sha='1' * 40), entry('c/y.py', sha='2' * 40)]
    selection = select_sources(entries, SourceBudget(10, 100_000, 10_000))
    assert len(selection.fetch) == 3 and selection.duplicates == 1
