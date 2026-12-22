import json
import threading
from pathlib import Path

import pytest

from backend.analysis.parsers import base as parser_base
from backend.config import SourceBudget
from backend.ingestion.github import Cancelled, NotFound
from backend.ingestion.transport import HttpResponse
from backend.persistence.store import Store

from .conftest import DEMO_ROOT, make_settings, make_transport, scan, volatile_free

APP = {
    'api/app.py': 'from api.routes import items\nfrom core import db\n',
    'api/routes/items.py': (
        'from fastapi import APIRouter\nfrom core.db import query\nrouter = APIRouter()\n\n'
        '@router.get("/items")\ndef list_items(q: str):\n    return query(q)\n'
    ),
    'core/db.py': 'import sqlite3\nfrom core import util\n\ndef query(q):\n    cur = sqlite3.connect("x").cursor()\n    cur.execute(f"SELECT * FROM t WHERE n = \'{q}\'")\n',
    'core/util.py': 'from core import db\n',
    'web/src/main.ts': "import { x } from './lib'\nfetch('/items')\n",
    'web/src/lib.ts': 'export const x = 1\n',
    'scripts/tool.go': 'package main\nimport "os"\nfunc main() { os.Exit(0) }\n',
    'README.md': '# widget\n',
    'node_modules/dep/index.js': 'module.exports = 1\n',
}


def test_full_scan_produces_graph_cycles_paths_and_legacy_fields():
    result, _, _ = scan(make_transport(files=APP))
    wire = result.to_wire()
    assert wire['commit_sha'] and wire['default_branch'] == 'main' and wire['ref'] == 'main'
    paths = {f['path'] for f in wire['files']}
    assert 'node_modules/dep/index.js' not in paths and 'README.md' in paths
    edges = {(e['source'], e['target']) for e in wire['graph']['edges']}
    assert ('api/app.py', 'api/routes/items.py') in edges and ('api/routes/items.py', 'core/db.py') in edges
    assert ('web/src/main.ts', 'web/src/lib.ts') in edges
    assert wire['graph']['cycles'] == [['core/db.py', 'core/util.py']] and not wire['graph']['is_dag']
    review = {p['entry_file']: p for p in wire['attack_paths']}
    items = review['api/routes/items.py']
    assert items['steps'] == ['api/routes/items.py', 'core/db.py'] and items['sink_type'] == 'database'
    assert 'does not show that this entry executes the sink' in items['rationale']
    assert wire['score_breakdown']['dependency_risk'] is None
    # v0.3 wire aliases are preserved.
    flow = wire['data_flows'][0]
    assert {'from', 'to', 'validation'} <= set(flow)
    assert 'desc' in wire['architecture'][0] and 'auth' in wire['entry_points'][0]
    assert {'why', 'fix', 'files', 'code_snippet'} <= set(wire['suggestions'][0])
    go = next(m for m in wire['modules'] if m['path'] == 'scripts/tool.go')
    assert go['parser'] == 'pattern' and go['imports'][0]['resolution'] == 'unresolved'
    assert any('line patterns only' in note for note in wire['limitations'])


def test_output_is_reproducible_and_cache_does_not_change_it():
    store = Store(':memory:')
    transport = make_transport(files=APP)
    cold, _, _ = scan(transport, store=store)
    requests_cold = len(transport.requests)
    warm, _, _ = scan(transport, store=store)
    assert warm.coverage.cache_hits == cold.coverage.source_files_analyzed
    assert len(transport.requests) - requests_cold == 3  # metadata, commit, tree; no blobs
    assert json.dumps(volatile_free(cold.to_wire()), sort_keys=True) == json.dumps(volatile_free(warm.to_wire()), sort_keys=True)


def test_cache_invalidation_on_content_and_parser_version(monkeypatch):
    store = Store(':memory:')
    scan(make_transport(files={'a.py': 'import os\n'}), store=store)
    changed, _, _ = scan(make_transport(files={'a.py': 'import os\nimport sys\n'}), store=store)
    assert changed.coverage.cache_hits == 0  # new blob SHA
    same, _, _ = scan(make_transport(files={'a.py': 'import os\nimport sys\n'}), store=store)
    assert same.coverage.cache_hits == 1
    monkeypatch.setattr('backend.pipeline.PARSER_VERSION', parser_base.PARSER_VERSION + 1)
    bumped, _, _ = scan(make_transport(files={'a.py': 'import os\nimport sys\n'}), store=store)
    assert bumped.coverage.cache_hits == 0


def test_empty_repository():
    result, _, _ = scan(make_transport(refs={'main': {}}))
    assert result.files == [] and result.graph.nodes == [] and result.score == 0
    assert result.limitations[0].startswith('The repository has no commits')


def test_single_file_repository():
    result, _, _ = scan(make_transport(files={'main.py': 'print("hi")\n'}))
    assert [f.path for f in result.files] == ['main.py'] and result.coverage.source_files_analyzed == 1
    assert [n.id for n in result.graph.nodes] == ['main.py'] and result.graph.edges == []


def test_unsupported_languages_only():
    result, _, _ = scan(make_transport(files={'a.rb': 'system("ls")\n', 'b.php': '<?php echo 1;\n', 'notes.txt': 'hi\n'}))
    assert {m.parser for m in result.modules} == {'pattern'}
    assert result.graph.edges == []


def test_parser_failure_is_recorded_not_fatal():
    result, store, ctx = scan(make_transport(files={'ok.py': 'x = 1\n', 'bad.py': 'def f(:\n  pass\n'}))
    assert result.coverage.parse_failures == 1
    bad = next(m for m in result.modules if m.path == 'bad.py')
    assert not bad.parse_ok and 'SyntaxError' in bad.parse_error
    assert any('Parser fallback for bad.py' in row['message'] for row in store.logs(ctx.scan_id))


def test_truncated_tree_is_flagged():
    result, _, _ = scan(make_transport(files=APP, truncate_trees=True))
    assert result.coverage.tree_truncated
    assert any('truncated tree' in note for note in result.limitations)


def test_tree_entry_cap():
    files = {f'm{i:03d}.py': f'x = {i}\n' for i in range(150)}
    result, _, _ = scan(make_transport(files=files), settings=make_settings(max_tree_entries=100))
    assert len(result.files) == 100 and result.coverage.tree_truncated
    assert any('50 tree entries' in note for note in result.limitations)


def test_rate_limit_during_blob_fetch_gives_partial_report():
    files = {f'pkg/m{i:02d}.py': f'import os\nx = {i}\n' for i in range(12)}

    def intercept(url, attempt):
        if '/git/blobs/' in url and url.endswith(tuple('0123456789abcdef'[:8])):
            return HttpResponse(403, b'{"message": "API rate limit exceeded"}', {'x-ratelimit-remaining': '0', 'x-ratelimit-reset': '9999999999'})
        return None

    settings = make_settings(fetch_concurrency=1)
    result, store, ctx = scan(make_transport(files=files, intercept=intercept), settings=settings)
    assert result.coverage.source_fetch_failures > 0
    assert result.coverage.source_files_analyzed < 12
    assert any('could not be downloaded' in note for note in result.limitations)
    assert any('rate limit' in row['message'].lower() for row in store.logs(ctx.scan_id))


def test_budget_limits_inspection():
    files = {f'svc{i}/handler.py': f'import os\nVERSION = {i}\n' * 20 for i in range(20)}
    settings = make_settings(source_budget=SourceBudget(max_files=5, max_bytes=100_000, max_file_bytes=10_000))
    result, _, _ = scan(make_transport(files=files), settings=settings)
    assert result.coverage.source_files_analyzed == 5
    assert any('15 of 20 source files were not inspected' in note for note in result.limitations)


def test_cancellation_stops_the_scan():
    cancel = threading.Event()

    def intercept(url, attempt):
        if '/git/blobs/' in url:
            cancel.set()
        return None

    with pytest.raises(Cancelled):
        scan(make_transport(files=APP, intercept=intercept), cancel=cancel)


def test_missing_repository_and_ref():
    with pytest.raises(NotFound):
        scan(make_transport(files=APP), ref='does-not-exist')


def test_demo_fixture_scan_is_stable():
    from backend.ingestion.fixture import FixtureTransport

    transport = FixtureTransport.from_directory('https://api.github.test', DEMO_ROOT)
    settings = make_settings()
    first, _, _ = _demo_scan(transport, settings)
    second, _, _ = _demo_scan(transport, settings)
    assert json.dumps(volatile_free(first.to_wire()), sort_keys=True) == json.dumps(volatile_free(second.to_wire()), sort_keys=True)
    assert ['api/auth.py', 'api/deps.py'] in first.graph.cycles
    assert first.coverage.parse_failures == 1


def _demo_scan(transport, settings):
    from backend.pipeline import ScanContext, run_scan

    store = Store(':memory:')
    store.create_scan('d', 'https://github.com/noesis-demo/inventory-service', None, True)
    ctx = ScanContext('d', 'noesis-demo', 'inventory-service', 'https://github.com/noesis-demo/inventory-service', None,
                      settings, store, transport, demo=True, sleep=lambda s: None)
    return run_scan(ctx), store, ctx


def test_export_is_written_and_sanitised(tmp_path: Path):
    files = {'cfg.py': 'TOKEN = "ghp_abcdefghijklmnopqrstuvwxyz0123"\n'}
    scan(make_transport(files=files), settings=make_settings(export_dir=tmp_path))
    exported = list(tmp_path.glob('noesis_widget_*.json'))
    assert len(exported) == 1
    text = exported[0].read_text()
    assert 'ghp_abcdefghijklmnopqrstuvwxyz0123' not in text and json.loads(text)['analysis']['repo_url']
