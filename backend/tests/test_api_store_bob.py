import json
import sys
import time
from pathlib import Path

import pytest
from starlette.testclient import TestClient

from backend.api.app import create_app
from backend.integrations import bob
from backend.models import AnalysisResult, ScoreBreakdown
from backend.persistence.store import Store

from .conftest import REPO_URL, make_settings, make_transport, scan

FILES = {
    'api/routes/items.py': 'from fastapi import APIRouter\nfrom core import db\nrouter = APIRouter()\n@router.get("/items")\ndef items():\n    return db.q()\n',
    'core/db.py': 'def q():\n    cursor.execute("SELECT 1")\n',
    'cfg.py': 'TOKEN = "ghp_abcdefghijklmnopqrstuvwxyz0123"\n',
}


def wait_for(client, scan_id, statuses=('completed', 'failed', 'cancelled'), timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        body = client.get(f'/api/analyze/{scan_id}/progress').json()
        if body['status'] in statuses:
            return body
        time.sleep(0.02)
    raise AssertionError(f'scan {scan_id} did not reach {statuses}')


@pytest.fixture
def client(tmp_path):
    transport = make_transport(refs={'main': FILES, 'v0': {k: v for k, v in FILES.items() if k != 'cfg.py'}})
    settings = make_settings(tmp_path)
    app = create_app(settings, transport_factory=lambda: transport, store=Store(':memory:'), sleep=lambda s: None, static_dir=None)
    with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)) as test_client:
        yield test_client


def test_v03_endpoints_and_contract(client):
    created = client.post('/api/analyze', json={'repo_url': REPO_URL})
    assert created.status_code == 200
    body = created.json()
    assert {'session_id', 'repo_url', 'status', 'created_at'} <= set(body) and body['status'] == 'queued'
    progress = wait_for(client, body['session_id'])
    assert progress['status'] == 'completed' and progress['progress'] == 100 and progress['stage'] == 'Complete'
    assert progress['log_lines'] and {'timestamp', 'level', 'message'} <= set(progress['log_lines'][0])
    assert progress['stats']['files_inspected'] == 3
    result = client.get(f"/api/analyze/{body['session_id']}/result")
    assert result.status_code == 200
    data = result.json()
    for key in ('score', 'score_breakdown', 'architecture', 'entry_points', 'data_flows', 'privilege_issues', 'suggestions',
                'file_risks', 'file_metrics', 'topology_nodes', 'topology_edges', 'source_evidence', 'attack_paths', 'coverage', 'created_at'):
        assert key in data
    assert 'ghp_abcdefghijklmnopqrstuvwxyz0123' not in result.text
    assert result.headers['cache-control'] == 'no-store' and "default-src 'self'" in result.headers['content-security-policy']
    assert client.get('/api/health').json()['status'] == 'healthy'


def test_input_errors(client):
    assert client.post('/api/analyze', json={'repo_url': 'https://gitlab.com/a/b'}).status_code == 422
    assert client.post('/api/analyze', content=b'{nope').status_code == 400
    assert client.post('/api/analyze', content=b'{"repo_url": "' + b'x' * 5000 + b'"}').status_code == 400
    assert client.get('/api/analyze/unknown/progress').status_code == 404
    assert client.get('/api/analyze/unknown/result').status_code == 404
    assert client.post('/api/analyze/unknown/cancel').status_code == 404
    assert client.get('/api/scans/compare', params={'base': 'a', 'head': 'b'}).status_code == 404


def test_failed_scan_reports_409(client):
    created = client.post('/api/analyze', json={'repo_url': REPO_URL, 'ref': 'missing'}).json()
    progress = wait_for(client, created['session_id'])
    assert progress['status'] == 'failed' and 'not found' in progress['error'].lower()
    assert client.get(f"/api/analyze/{created['session_id']}/result").status_code == 409


def test_history_compare_impact_search(client):
    old = client.post('/api/analyze', json={'repo_url': REPO_URL, 'ref': 'v0'}).json()['session_id']
    wait_for(client, old)
    new = client.post('/api/analyze', json={'repo_url': REPO_URL}).json()['session_id']
    wait_for(client, new)
    history = client.get('/api/scans', params={'repo_url': REPO_URL}).json()['items']
    assert [row['id'] for row in history[:2]] == [new, old]
    diff = client.get('/api/scans/compare', params={'base': old, 'head': new}).json()
    assert diff['files']['added']['items'] == ['cfg.py']
    assert [e['category'] for e in diff['evidence']['new']['items']] == ['secret']
    impact = client.get(f'/api/scans/{new}/impact', params={'path': 'core/db.py'}).json()
    assert [d['path'] for d in impact['direct_dependents']] == ['api/routes/items.py']
    assert client.get(f'/api/scans/{new}/impact').status_code == 400
    found = client.get(f'/api/scans/{new}/search', params={'q': 'items'}).json()
    assert found['items'][0]['path'] == 'api/routes/items.py'


def test_cancel_endpoint(tmp_path):
    import threading

    gate = threading.Event()

    def intercept(url, attempt):
        if '/git/blobs/' in url:
            gate.wait(5)
        return None

    transport = make_transport(files=FILES, intercept=intercept)
    app = create_app(make_settings(tmp_path), transport_factory=lambda: transport, store=Store(':memory:'), static_dir=None)
    with TestClient(app, base_url='http://127.0.0.1', client=('127.0.0.1', 50000)) as test_client:
        scan_id = test_client.post('/api/analyze', json={'repo_url': REPO_URL}).json()['session_id']
        wait_for(test_client, scan_id, statuses=('running',))
        assert test_client.post(f'/api/analyze/{scan_id}/cancel').json()['cancelled']
        gate.set()
        progress = wait_for(test_client, scan_id)
        assert progress['status'] == 'cancelled'
        assert test_client.get(f'/api/analyze/{scan_id}/result').status_code == 409
        assert not test_client.post(f'/api/analyze/{scan_id}/cancel').json()['cancelled']


def test_restart_recovery_and_expiry(tmp_path):
    clock = [1_000.0]
    store = Store(tmp_path / 'db.sqlite3', clock=lambda: clock[0])
    store.create_scan('running', REPO_URL, None, False)
    store.update_scan('running', status='running', progress=40)
    store.create_scan('done', REPO_URL, None, False)
    store.finish_scan('done', 'completed', result={'score': 1})
    store.close()
    reopened = Store(tmp_path / 'db.sqlite3', clock=lambda: clock[0])
    assert reopened.recover_interrupted() == 1
    recovered = reopened.get_scan('running')
    assert recovered['status'] == 'failed' and 'restarted' in recovered['error'] and recovered['progress'] == 40
    clock[0] += 3600 * 24 * 8
    removed = reopened.purge(ttl_seconds=3600 * 24 * 7, max_scans=100, cache_max_rows=10)
    assert removed['expired'] == 2 and reopened.get_scan('done') is None


def test_parse_cache_eviction_keeps_recently_used(store):
    clock = [0.0]
    store._clock = lambda: clock[0]
    for i in range(5):
        clock[0] += 1
        store.put_parse(f'{i:040x}', 'Python', 4, {'i': i})
    clock[0] += 1
    store.get_parse(f'{0:040x}', 'Python', 4)
    store.purge(ttl_seconds=1e9, max_scans=10, cache_max_rows=2)
    assert store.cached_keys([f'{i:040x}' for i in range(5)], 4) == {(f'{0:040x}', 'Python'), (f'{4:040x}', 'Python')}


# IBM Bob ---------------------------------------------------------------------------------

def test_parse_response_variants():
    assert bob.parse_response('{"suggestions": []}') == {'suggestions': []}
    wrapped = 'Here you go:\n```json\n{"privilege_issues": [{"component": "a", "issue": "b", "severity": "high"}]}\n```'
    assert bob.parse_response(wrapped)['privilege_issues'][0]['component'] == 'a'
    assert 'entry_points' in bob.parse_response('{"note": 1} then {"entry_points": []}')
    with pytest.raises(bob.BobError):
        bob.parse_response('no json at all')


def _minimal_result():
    return AnalysisResult(session_id='s', repo_url=REPO_URL, score=1,
                          score_breakdown=ScoreBreakdown(authentication=0, authorization=0, input_validation=0, data_exposure=0))


def test_merge_marks_provenance_and_rejects_invalid_items():
    result = _minimal_result()
    accepted, rejected = bob.merge(result, {
        'architecture': [{'name': 'api', 'desc': 'routes'}],
        'privilege_issues': [{'component': 'x', 'issue': 'y', 'severity': 'high'}, {'component': 'bad', 'severity': 'extreme'}],
        'suggestions': [{'why': 'a', 'fix': 'b', 'severity': 'low'}, 'not-a-dict'],
    })
    assert accepted == {'architecture': 1, 'entry_points': 0, 'privilege_issues': 1, 'suggestions': 1} and rejected == 2
    assert all(item.provenance == 'bob' for item in result.privilege_issues + result.suggestions + result.architecture)


def test_prompt_contains_no_source_content_and_is_redacted():
    result, _, _ = scan(make_transport(files={**FILES, 'core/db.py': 'SECRET_MARKER_BODY = 1\npassword = "hunter2hunter2"\n'}))
    prompt = bob.build_prompt(result)
    assert 'SECRET_MARKER_BODY' not in prompt and 'hunter2hunter2' not in prompt and 'ghp_abcdefghijklmnopqrstuvwxyz0123' not in prompt
    assert 'core/db.py' in prompt


def _fake_cli(tmp_path, body, exit_code=0):
    script = tmp_path / 'fake_bob.py'
    script.write_text(f'import sys\nsys.stdin.read()\nprint({body!r})\nsys.exit({exit_code})\n')
    return f'{sys.executable} {script}'


def test_cli_mode_merges_findings(tmp_path):
    payload = json.dumps({'suggestions': [{'why': 'bob says', 'fix': 'do x', 'files': ['a.py'], 'severity': 'medium', 'effort': 'low'}]})
    settings = make_settings(tmp_path, bob_mode='cli', bob_cli_command=_fake_cli(tmp_path, payload), export_dir=tmp_path / 'exports')
    result, _, _ = scan(make_transport(files=FILES), settings=settings)
    assert any(s.provenance == 'bob' and s.reason == 'bob says' for s in result.suggestions)
    assert result.diagnostics['bob']['ok'] and list((tmp_path / 'exports').glob('*.json'))


def test_cli_failure_keeps_local_report(tmp_path):
    settings = make_settings(tmp_path, bob_mode='cli', bob_cli_command=_fake_cli(tmp_path, 'boom', exit_code=3), export_dir=tmp_path)
    result, _, _ = scan(make_transport(files=FILES), settings=settings)
    assert not result.diagnostics['bob']['ok'] and 'exited with 3' in result.diagnostics['bob']['error']
    assert result.limitations[0].startswith('IBM Bob (cli) failed') and result.graph.nodes


def test_cli_timeout_and_missing_binary(tmp_path):
    slow = tmp_path / 'slow.py'
    slow.write_text('import time\ntime.sleep(5)\n')
    with pytest.raises(bob.BobError, match='did not finish'):
        bob.run_cli('x', f'{sys.executable} {slow}', timeout_s=0.5)
    with pytest.raises(bob.BobError, match='not found'):
        bob.run_cli('x', '/nonexistent/bob-binary', timeout_s=1)
    with pytest.raises(bob.BobError):
        bob.run_cli('x', '', timeout_s=1)
