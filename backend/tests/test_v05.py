from copy import deepcopy
import random
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from backend.analysis.compare import compare_results
from backend.analysis.graph.digraph import DiGraph, condense, transitive_dependent_counts
from backend.analysis.parsers import parse_source
from backend.api.app import create_app
from backend.config import ConfigError, load_settings
from backend.persistence.store import Store
from .conftest import REPO_URL, make_settings, make_transport, scan
from .test_api_store_bob import wait_for


def test_duplicate_paths_keep_relative_import_identity(monkeypatch):
    import backend.pipeline as pipeline
    actual = pipeline.parse_source
    calls = []
    def track(text, language):
        calls.append((text, language))
        return actual(text, language)
    monkeypatch.setattr(pipeline, 'parse_source', track)
    source = 'from . import sibling\n'
    transport = make_transport(files={'a/mod.py': source, 'b/mod.py': source,
                                      'a/sibling.py': 'a = 1\n', 'b/sibling.py': 'b = 2\n'})
    result, _, _ = scan(transport)
    assert len(result.modules) == 4
    assert calls.count((source, 'Python')) == 1
    assert len([u for u in transport.requests if '/git/blobs/' in u]) == 3
    assert {(e.source, e.target) for e in result.graph.edges} == {('a/mod.py', 'a/sibling.py'), ('b/mod.py', 'b/sibling.py')}


def evidence_scan(source):
    return scan(make_transport(files={'a.py': source}))[0].to_wire()


def test_uninspected_and_partial_evidence_is_unverified():
    base = evidence_scan('eval(x)\n')
    head = deepcopy(base)
    head['files'][0]['inspected'] = False
    head['source_evidence'] = []
    assert compare_results(base, head)['evidence']['unverified']['total'] == 1
    head['files'] = []
    head['coverage']['tree_truncated'] = True
    assert compare_results(base, head)['evidence']['unverified']['total'] == 1
    head['coverage']['tree_truncated'] = False
    assert compare_results(base, head)['evidence']['removed_with_file']['total'] == 1
    assert compare_results(head, base)['evidence']['new']['total'] == 1


def test_multiset_matching_and_nonmutation():
    base = evidence_scan('eval(x)\neval(x)\n')
    head = evidence_scan('# shifted\neval(x)\n')
    before = deepcopy(base), deepcopy(head)
    diff = compare_results(base, head)['evidence']
    assert diff['unchanged']['total'] == diff['no_longer_observed']['total'] == 1
    assert diff['resolved']['total'] == 0
    assert (base, head) == before
    base['files'][0]['inspected'] = False
    base['source_evidence'] = []
    assert compare_results(base, head)['evidence']['newly_observed']['total'] == 1


@pytest.mark.parametrize('seed', range(5))
def test_memory_fallback_matches_bitset(seed):
    rng = random.Random(seed)
    nodes = [str(i) for i in range(40)]
    graph = DiGraph(nodes, [(a, b) for a in nodes for b in nodes if rng.random() < .035])
    dag = condense(graph)
    expected = transitive_dependent_counts(graph, dag, memory_budget=10**8)
    assert transitive_dependent_counts(graph, dag, memory_budget=0) == expected
    assert transitive_dependent_counts(graph, dag, memory_budget=2 * len(dag.members) * 76) == expected


def test_self_import_is_a_cycle():
    result, _, _ = scan(make_transport(files={'a.py': 'import a\n'}))
    assert result.graph.cycles == [['a.py']]
    assert not result.graph.is_dag
    assert result.graph.nodes[0].dependents == 0


def test_local_boundary_and_preview(tmp_path):
    transport = make_transport(files={'a.py': 'TOKEN = "ghp_abcdefghijklmnopqrstuvwxyz0123"\neval(x)\n'})
    app = create_app(make_settings(tmp_path), transport_factory=lambda: transport, store=Store(':memory:'), static_dir=None)
    with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)) as client:
        assert client.get('/api/scans', headers={'Host': 'attacker.example'}).status_code == 403
        assert client.get('/api/scans', headers={'Origin': 'https://attacker.example'}).status_code == 403
        scan_id = client.post('/api/analyze', json={'repo_url': REPO_URL}).json()['session_id']
        assert wait_for(client, scan_id)['status'] == 'completed'
        response = client.get(f'/api/scans/{scan_id}/source', params={'path': 'a.py', 'line': 2})
        assert response.status_code == 200 and response.json()['lines'][1] == 'eval(x)'
        assert 'ghp_abcdefghijklmnopqrstuvwxyz0123' not in response.text
        assert response.headers['cache-control'] == 'no-store'
        assert client.get(f'/api/scans/{scan_id}/source', params={'path': '../a.py'}).status_code == 404
    with pytest.raises(ConfigError):
        load_settings({'HOST': '0.0.0.0'})


def test_public_demo_cannot_see_live_database(tmp_path):
    live = Store(tmp_path / 'noesis.sqlite3')
    live.create_scan('private-id', 'https://github.com/private/example', None, False)
    app = create_app(load_settings({'NOESIS_DEMO_MODE': 'true', 'HOST': '0.0.0.0', 'NOESIS_DATA_DIR': str(tmp_path)}), store=live, static_dir=None)
    with TestClient(app) as client:
        assert client.get('/api/scans').json()['items'] == []
        assert client.get('/api/analyze/private-id/progress').status_code == 404
        assert client.post('/api/analyze', json={'repo_url': REPO_URL}).status_code == 403
    live.close()


@pytest.mark.parametrize('source,expected', [
    ('import type { User } from "./types";\nexport { x } from "./module";', {'./types', './module'}),
    ('const str = "import x from \\"fake\\"";\n// import x from "fake"\nimport "./real";', {'./real'}),
    ('const value = /import fake from "bad"/g;\nconst m = import("./lazy");', {'./lazy'}),
    ('const x = a?.b ?? 1;\nconst value = `${x}-${`${x}`}`;\nimport { f } from "./ok";', {'./ok'}),
])
def test_modern_typescript_lexer(source, expected):
    parsed, _ = parse_source(source, 'TypeScript')
    assert {item.specifier for item in parsed.imports} == expected
