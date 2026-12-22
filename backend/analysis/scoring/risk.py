"""Review-priority scoring.

These numbers rank where a reviewer should look first. They are not
probabilities and not exploitability ratings. Every weight is a named
constant so the formula in ALGORITHMS.md and the code cannot drift apart.
"""

from __future__ import annotations

from collections import Counter
from typing import Iterable

FILE_BASE = 15
FILE_ROLE_BONUS = {'auth': 12, 'admin': 12, 'database': 8, 'api': 6}
FILE_ENTRY_BONUS = 10
FILE_SIGNAL_WEIGHTS = {
    ('secret', 'critical'): 40,
    ('dangerous', 'high'): 30,
    ('dangerous', 'medium'): 15,
    ('database', 'high'): 25,
    ('database', 'medium'): 10,
    ('external', 'medium'): 8,
    ('route', 'low'): 6,
}
# Protective constructs observed in the same file lower the score slightly.
FILE_PROTECTIVE_CREDIT = {'auth': 6, 'validation': 4}

PATH_BASE = 20
PATH_NO_AUTH = 15
PATH_NO_VALIDATION = 15
PATH_SINK = {'dangerous': 30, 'database': 20, 'external': 10}
PATH_SQL_FORMATTING = 10
PATH_SECRET_ON_PATH = 10
PATH_HOP_PENALTY = 3
PATH_CAP = 95

FACTOR_WEIGHTS = {
    'authentication': 0.24,
    'authorization': 0.27,
    'input_validation': 0.20,
    'data_exposure': 0.19,
    'dependency_risk': 0.10,
}


def severity_for(score: int) -> str:
    if score >= 80:
        return 'critical'
    if score >= 60:
        return 'high'
    if score >= 40:
        return 'medium'
    return 'low'


def file_score(role: str, is_entry: bool, signals: Iterable[tuple[str, str]], path_score: int | None) -> tuple[int, list[str]]:
    """signals: (category, severity) pairs for the file."""
    score = FILE_BASE + FILE_ROLE_BONUS.get(role, 0) + (FILE_ENTRY_BONUS if is_entry else 0)
    issues: list[str] = []
    seen = Counter(signals)
    categories = {category for category, _ in seen}
    for (category, severity), weight in FILE_SIGNAL_WEIGHTS.items():
        if (category, severity) in seen:
            score += weight
    labels = {
        'secret': 'Credential-like literal in source',
        'dangerous': 'Execution, deserialisation or raw-HTML sink',
        'database': 'Database operation',
        'external': 'Outbound network call',
        'route': 'Declares HTTP routes',
    }
    for category in ('secret', 'dangerous', 'database', 'external', 'route'):
        if category in categories:
            issues.append(labels[category])
    if ('database', 'high') in seen:
        issues.append('SQL text built from formatted strings')
    for category, credit in FILE_PROTECTIVE_CREDIT.items():
        if category in categories:
            score -= credit
    if path_score is not None and path_score > score:
        score = path_score
        issues.append('Entry file on a review path')
    return max(0, min(100, score)), issues


def path_score(auth_observed: bool, validation_observed: bool, sink_type: str | None, sql_formatting: bool, secret_on_path: bool, hops: int) -> int:
    score = PATH_BASE
    if not auth_observed:
        score += PATH_NO_AUTH
    if not validation_observed:
        score += PATH_NO_VALIDATION
    if sink_type:
        score += PATH_SINK[sink_type]
    if sql_formatting:
        score += PATH_SQL_FORMATTING
    if secret_on_path:
        score += PATH_SECRET_ON_PATH
    score -= PATH_HOP_PENALTY * max(0, hops)
    return max(0, min(PATH_CAP, score))


def score_breakdown(
    entries: list[dict],
    privileged_entries: list[dict],
    sink_paths: list[dict],
    evidence_counts: Counter,
    secret_files: int,
) -> dict:
    """Factor scores 0-100 plus the basis for each, in words.

    A factor with nothing to observe scores 0; the basis says so. The
    constant offsets (15, 20) apply only when there is something to rate.

    entries: inspected entry files with an `auth_observed` flag.
    privileged_entries: the subset whose role is admin/auth.
    sink_paths: review paths that reach a sink, with `validation_observed`.
    """
    basis: dict[str, str] = {}
    if entries:
        missing = sum(1 for e in entries if not e['auth_observed'])
        authentication = round(15 + 50 * missing / len(entries))
        basis['authentication'] = f'{missing} of {len(entries)} inspected entry files show no authentication construct'
    else:
        authentication = 0
        basis['authentication'] = 'No entry files were inspected'

    if privileged_entries:
        missing = sum(1 for e in privileged_entries if not e['auth_observed'])
        authorization = round(20 + 60 * missing / len(privileged_entries))
        basis['authorization'] = f'{missing} of {len(privileged_entries)} admin/auth entry files show no authentication construct'
    else:
        authorization = 0
        basis['authorization'] = 'No admin or auth entry files were inspected'

    if sink_paths:
        missing = sum(1 for p in sink_paths if not p['validation_observed'])
        input_validation = round(15 + 55 * missing / len(sink_paths))
        basis['input_validation'] = f'{missing} of {len(sink_paths)} review paths reach a sink without a validation construct in the entry file'
    else:
        input_validation = 0
        basis['input_validation'] = 'No review path reached a sink'

    dangerous = min(evidence_counts.get('dangerous', 0), 5)
    database = min(evidence_counts.get('database', 0), 5)
    data_exposure = min(100, 25 * secret_files + 8 * dangerous + 3 * database)
    def count(n: int, noun: str) -> str:
        return f'{n} {noun}' if n == 1 else f'{n} {noun}s'

    basis['data_exposure'] = (
        f'{count(secret_files, "file")} with credential-like literals, '
        f'{count(evidence_counts.get("dangerous", 0), "sink signal")}, '
        f'{count(evidence_counts.get("database", 0), "database signal")}'
    )
    basis['dependency_risk'] = 'Not assessed: package versions are not resolved against an advisory database'
    return {
        'authentication': authentication,
        'authorization': authorization,
        'input_validation': input_validation,
        'data_exposure': data_exposure,
        'dependency_risk': None,
        'basis': basis,
    }


def aggregate(breakdown: dict) -> int:
    """Weighted mean over assessed factors; unassessed factors are excluded
    and the remaining weights renormalised."""
    total = 0.0
    weight_sum = 0.0
    for name, weight in FACTOR_WEIGHTS.items():
        value = breakdown.get(name)
        if value is None:
            continue
        total += value * weight
        weight_sum += weight
    return round(total / weight_sum) if weight_sum else 0
