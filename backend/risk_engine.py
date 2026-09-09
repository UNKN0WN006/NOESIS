"""Transparent exploitability scoring for NOESIS."""

from typing import Any, Dict

try:
    from .schemas import ScoreBreakdown
except ImportError:
    from schemas import ScoreBreakdown


def calculate_exploitability_score(analysis: Dict[str, Any]) -> int:
    """Combine five explainable factors into one 0-100 score."""
    breakdown = analysis.get('score_breakdown', {})
    weights = {
        'authentication': 0.24,
        'authorization': 0.27,
        'input_validation': 0.20,
        'data_exposure': 0.19,
        'dependency_risk': 0.10,
    }
    composite = sum(float(breakdown.get(name, 50)) * weight for name, weight in weights.items())

    critical = sum(1 for issue in analysis.get('privilege_issues', []) if issue.get('severity') == 'critical')
    dangerous = sum(1 for item in analysis.get('source_evidence', []) if item.get('category') == 'dangerous')
    composite *= min(1.0 + critical * 0.04 + min(dangerous, 4) * 0.015, 1.35)
    return min(round(composite), 100)


def calculate_score_breakdown(repo_snapshot: Dict[str, Any], analysis: Dict[str, Any]) -> ScoreBreakdown:
    """Derive factor scores, preferring inspected source evidence when present."""
    entry_points = analysis.get('entry_points', [])
    attack_paths = analysis.get('attack_paths', [])
    evidence = analysis.get('source_evidence', [])
    privilege_issues = analysis.get('privilege_issues', [])

    if attack_paths:
        without_auth = sum(1 for path in attack_paths if not path.get('auth_observed'))
        authentication = int(18 + 48 * (without_auth / len(attack_paths)))
        without_validation = sum(1 for path in attack_paths if not path.get('validation_observed'))
        input_validation = int(18 + 52 * (without_validation / len(attack_paths)))
    elif entry_points:
        unknown = sum(1 for ep in entry_points if not ep.get('auth_method'))
        authentication = int(24 + 36 * (unknown / len(entry_points)))
        input_validation = 35
    else:
        authentication = 20
        input_validation = 20

    authz_findings = sum(
        1 for issue in privilege_issues
        if issue.get('severity') in {'high', 'critical'} and any(
            word in (issue.get('issue') or '').lower() for word in ('auth', 'privilege', 'admin', 'access')
        )
    )
    authorization = min(20 + authz_findings * 22, 100)

    secret_count = sum(1 for item in evidence if item.get('category') == 'secret')
    dangerous_count = sum(1 for item in evidence if item.get('category') == 'dangerous')
    database_count = sum(1 for item in evidence if item.get('category') == 'database')
    if evidence:
        data_exposure = min(18 + secret_count * 28 + dangerous_count * 10 + min(database_count, 4) * 4, 100)
    else:
        data_exposure = min(15 + len(repo_snapshot.get('critical_files', [])) * 10, 70)

    # NOESIS v0.3 resolves local imports but does not yet audit package versions/CVEs.
    dependency_risk = 30

    return ScoreBreakdown(
        authentication=authentication,
        authorization=authorization,
        input_validation=input_validation,
        data_exposure=data_exposure,
        dependency_risk=dependency_risk,
    )
