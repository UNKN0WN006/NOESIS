from collections import Counter

from backend.analysis.compare import compare_results
from backend.analysis.engine import evidence_id, next_route_path
from backend.analysis.scoring import risk

from .conftest import make_transport, scan


def test_next_js_route_conventions():
    assert next_route_path('pages/api/users/[id].ts') == '/api/users/[id]'
    assert next_route_path('src/pages/api/index.ts') == '/api'
    assert next_route_path('app/(admin)/settings/route.ts') == '/settings'
    assert next_route_path('src/app/api/items/route.js') == '/api/items'
    assert next_route_path('src/components/Button.tsx') is None


def test_next_handlers_become_routes():
    files = {'app/api/items/route.ts': "export async function GET() { return fetch('https://x') }\nexport const POST = async () => {}\n"}
    result, _, _ = scan(make_transport(files=files))
    module = result.modules[0]
    assert {(r.method, r.path) for r in module.routes} == {('GET', '/api/items'), ('POST', '/api/items')}


def test_evidence_fingerprint_ignores_line_and_whitespace():
    assert evidence_id('a.py', 'dangerous', 'py.eval', 'eval( x )') == evidence_id('a.py', 'dangerous', 'py.eval', '  EVAL(  x  ) ')
    assert evidence_id('a.py', 'dangerous', 'py.eval', 'eval(x)') != evidence_id('b.py', 'dangerous', 'py.eval', 'eval(x)')


def test_aggregate_excludes_unassessed_factors():
    breakdown = {'authentication': 50, 'authorization': 50, 'input_validation': 50, 'data_exposure': 50, 'dependency_risk': None}
    assert risk.aggregate(breakdown) == 50
    assert risk.aggregate({**breakdown, 'dependency_risk': 100}) == 55
    assert risk.aggregate({}) == 0


def test_factor_basis_is_explained_and_zero_without_evidence():
    empty = risk.score_breakdown([], [], [], Counter(), 0)
    assert all(empty[name] == 0 for name in ('authentication', 'authorization', 'input_validation', 'data_exposure'))
    assert empty['dependency_risk'] is None and 'Not assessed' in empty['basis']['dependency_risk']
    some = risk.score_breakdown([{'auth_observed': False}, {'auth_observed': True}], [], [{'validation_observed': False}], Counter(dangerous=2), 1)
    assert some['authentication'] == 40 and some['input_validation'] == 70 and some['data_exposure'] == 41
    assert some['basis']['authentication'] == '1 of 2 inspected entry files show no authentication construct'


def test_path_score_bounds_and_hop_penalty():
    worst = risk.path_score(False, False, 'dangerous', True, True, 0)
    assert worst == risk.PATH_CAP
    assert risk.path_score(True, True, None, False, False, 0) == risk.PATH_BASE
    assert risk.path_score(False, False, 'database', False, False, 3) == risk.path_score(False, False, 'database', False, False, 0) - 9
    assert risk.severity_for(80) == 'critical' and risk.severity_for(39) == 'low'


def test_file_score_rewards_protection_only_slightly():
    bare, _ = risk.file_score('api', True, [('route', 'low'), ('database', 'high')], None)
    guarded, issues = risk.file_score('api', True, [('route', 'low'), ('database', 'high'), ('auth', 'low'), ('validation', 'low')], None)
    assert bare - guarded == 10 and 'SQL text built from formatted strings' in issues


def test_compare_matches_moved_evidence_and_detects_content_changes():
    base_files = {'a.py': 'import os\nos.system("x")\n', 'b.py': 'x = 1\n'}
    head_files = {'a.py': '# moved down\n\nimport os\nos.system("x")\n', 'b.py': 'x = 2\n', 'c.py': 'eval(y)\n'}
    base, _, _ = scan(make_transport(files=base_files))
    head, _, _ = scan(make_transport(files=head_files))
    diff = compare_results(base.to_wire(), head.to_wire())
    assert diff['files']['added']['items'] == ['c.py']
    assert diff['files']['modified']['items'] == ['a.py', 'b.py']  # b.py keeps its size but not its SHA
    assert [e['path'] for e in diff['evidence']['new']['items']] == ['c.py']
    assert diff['evidence']['new']['items'][0]['file_in_base'] is False
    assert diff['evidence']['resolved']['total'] == 0


def test_compare_rejects_different_repositories():
    base, _, _ = scan(make_transport(files={'a.py': ''}))
    other = {**base.to_wire(), 'repo_url': 'https://github.com/other/repo'}
    try:
        compare_results(base.to_wire(), other)
    except ValueError as error:
        assert 'different repositories' in str(error)
    else:
        raise AssertionError('expected ValueError')
