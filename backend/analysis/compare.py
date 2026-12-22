"""Difference between two completed scans of the same repository.

Files are matched by path and compared by git blob SHA, which is a hash of
content. Evidence is matched by its fingerprint, which ignores line numbers,
so code that only moved is not reported as new.
"""

from __future__ import annotations

from typing import Any


def _edge_set(result: dict[str, Any]) -> set[tuple[str, str]]:
    return {(e['source'], e['target']) for e in result.get('graph', {}).get('edges', [])}


def _cycles(result: dict[str, Any]) -> set[tuple[str, ...]]:
    return {tuple(sorted(group)) for group in result.get('graph', {}).get('cycles', [])}


def compare_results(base: dict[str, Any], head: dict[str, Any], limit: int = 500) -> dict[str, Any]:
    if base.get('repo_url') != head.get('repo_url'):
        raise ValueError('Scans belong to different repositories')

    base_files = {f['path']: f for f in base.get('files', [])}
    head_files = {f['path']: f for f in head.get('files', [])}
    added = sorted(set(head_files) - set(base_files))
    removed = sorted(set(base_files) - set(head_files))
    def differs(path: str) -> bool:
        a, b = base_files[path], head_files[path]
        if a.get('sha') and b.get('sha'):
            return a['sha'] != b['sha']
        return a.get('size') != b.get('size')

    changed = sorted(path for path in set(base_files) & set(head_files) if differs(path))

    from collections import defaultdict

    def buckets(result):
        groups = defaultdict(list)
        for row in result.get('source_evidence', []):
            if row.get('id'):
                groups[row['id']].append(row)
        for rows in groups.values():
            rows.sort(key=lambda row: row['line'])
        return groups

    def observed_paths(result, files):
        if result.get('coverage', {}).get('evidence_truncated'):
            return set()
        return {m['path'] for m in result.get('modules', [])
                if m.get('parse_ok') and not m.get('signals_dropped') and files.get(m['path'], {}).get('inspected')}

    observed_base = observed_paths(base, base_files)
    observed_head = observed_paths(head, head_files)

    def complete_tree(result):
        return not result.get('coverage', {}).get('tree_truncated', True)

    states = {key: [] for key in ('new', 'newly_observed', 'no_longer_observed', 'removed_with_file', 'unverified', 'unchanged')}
    before, after = buckets(base), buckets(head)
    for key in sorted(before.keys() | after.keys()):
        old, current = before[key], after[key]
        matched = min(len(old), len(current))
        states['unchanged'].extend(dict(row) for row in current[:matched])
        for row in current[matched:]:
            path = row['path']
            inspected = path in observed_base
            state = 'new' if inspected or (path not in base_files and complete_tree(base)) else 'newly_observed'
            states[state].append(dict(row, file_in_base=path in base_files, previously_inspected=inspected))
        for row in old[matched:]:
            path = row['path']
            if path not in head_files and complete_tree(head):
                state = 'removed_with_file'
            elif path in observed_head and path in observed_base:
                state = 'no_longer_observed'
            else:
                state = 'unverified'
            states[state].append(dict(row))
    for rows in states.values():
        rows.sort(key=lambda row: (row['path'], row['line'], row['id']))

    base_edges, head_edges = _edge_set(base), _edge_set(head)
    base_cycles, head_cycles = _cycles(base), _cycles(head)

    def clip(items: list) -> dict[str, Any]:
        return {'total': len(items), 'items': items[:limit], 'truncated': len(items) > limit}

    return {
        'base': {'session_id': base.get('session_id'), 'commit_sha': base.get('commit_sha'), 'created_at': base.get('created_at'), 'score': base.get('score')},
        'head': {'session_id': head.get('session_id'), 'commit_sha': head.get('commit_sha'), 'created_at': head.get('created_at'), 'score': head.get('score')},
        'score_delta': (head.get('score') or 0) - (base.get('score') or 0),
        'files': {'added': clip(added), 'removed': clip(removed), 'modified': clip(changed)},
        'evidence': {**{key: clip(rows) for key, rows in states.items()}, 'resolved': clip([])},
        'edges': {
            'added': clip([{'source': s, 'target': t} for s, t in sorted(head_edges - base_edges)]),
            'removed': clip([{'source': s, 'target': t} for s, t in sorted(base_edges - head_edges)]),
        },
        'cycles': {
            'introduced': [list(c) for c in sorted(head_cycles - base_cycles)],
            'resolved': [list(c) for c in sorted(base_cycles - head_cycles)],
        },
        'notes': [
            'Files are compared by path and blob SHA; a renamed file appears as removed plus added.',
            'Evidence is matched by a fingerprint of path, rule and normalised snippet.',
            'Absence is not proof of remediation. Partial trees, failed parses and capped evidence make unmatched evidence unverified. The legacy resolved field is intentionally empty.',
        ],
    }
