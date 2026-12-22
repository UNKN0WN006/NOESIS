"""Dependency-impact queries for one scan.

Answers "if this module changes, which modules import it, directly or
transitively?" from the static import graph. The answer is about import
relationships only: an importer may never call the changed code, and code
can be reached without an import (dependency injection, reflection, HTTP).
"""

from __future__ import annotations

from collections import Counter
from functools import lru_cache
from typing import Any

from .digraph import DiGraph, bfs, condense, strongly_connected_components


class ImpactAnalyzer:
    def __init__(self, graph_payload: dict[str, Any], files: list[dict[str, Any]], coverage: dict[str, Any]):
        node_rows = graph_payload.get('nodes', [])
        edge_rows = graph_payload.get('edges', [])
        self._meta = {row['id']: row for row in node_rows}
        self.graph = DiGraph((row['id'] for row in node_rows), ((e['source'], e['target']) for e in edge_rows))
        self._edge_kinds = {(e['source'], e['target']): e.get('kinds', []) for e in edge_rows}
        components = strongly_connected_components(self.graph)
        self.condensation = condense(self.graph, components)
        self._roles = {row['path']: row.get('role', 'core') for row in files}
        self._inspected = {row['path'] for row in files if row.get('inspected')}
        self._source_files = sum(1 for row in files if row.get('source'))
        self._uninspected_sources = max(0, self._source_files - len(self._inspected))
        self._coverage = coverage
        # Results are immutable for a completed scan, and the UI asks again
        # whenever a module is re-selected. Bounded: each entry is O(limit).
        self.query = lru_cache(maxsize=256)(self._query)  # type: ignore[method-assign]

    def _query(self, path: str, limit: int = 500) -> dict[str, Any]:
        node = self.graph.index.get(path)
        if node is None:
            return self._not_in_graph(path)
        names = self.graph.names
        forward_reach = bfs(self.graph.forward, node)
        reverse_reach = bfs(self.graph.reverse, node)
        component = self.condensation.component_of[node]
        members = self.condensation.members[component]
        cycle = [names[m] for m in members] if len(members) > 1 or self.graph.has_self_loop(node) else []

        affected = Counter(self._roles.get(names[n], 'core') for n, _ in reverse_reach)
        dependents_inspected = sum(1 for n, _ in reverse_reach if names[n] in self._inspected)
        max_depth = max((depth for _, depth in reverse_reach), default=0)

        def edge(source: int, target: int) -> dict[str, Any]:
            return {'path': names[target] if source == node else names[source],
                    'kinds': self._edge_kinds.get((names[source], names[target]), [])}

        limitations = [
            'Import edges show that one module names another. They do not show that code runs.',
            'Edges are known only for inspected files; importers among uninspected files are not visible.',
        ]
        if path not in self._inspected:
            limitations.append('This module was not inspected, so its own imports (dependencies) are unknown.')
        if self._coverage.get('tree_truncated'):
            limitations.append('GitHub returned a truncated tree; some modules are missing entirely.')

        return {
            'path': path,
            'in_graph': True,
            'inspected': path in self._inspected,
            'role': self._roles.get(path, 'core'),
            'direct_dependencies': [edge(node, target) for target in self.graph.forward[node]],
            'direct_dependents': [edge(source, node) for source in self.graph.reverse[node]],
            'transitive_dependencies': len(forward_reach),
            'transitive_dependents': {
                'total': len(reverse_reach),
                'max_depth': max_depth,
                'items': [{'path': names[n], 'depth': d} for n, d in reverse_reach[:limit]],
                'truncated': len(reverse_reach) > limit,
            },
            'cycle_group': cycle,
            'affected_components': dict(sorted(affected.items())),
            'coverage': {
                'dependents_inspected': dependents_inspected,
                'dependents_total': len(reverse_reach),
                'graph_nodes': len(self.graph),
                'uninspected_source_files': self._uninspected_sources,
            },
            'limitations': limitations,
        }

    def _not_in_graph(self, path: str) -> dict[str, Any]:
        known = path in self._roles
        return {
            'path': path,
            'in_graph': False,
            'inspected': path in self._inspected,
            'role': self._roles.get(path),
            'direct_dependencies': [],
            'direct_dependents': [],
            'transitive_dependencies': 0,
            'transitive_dependents': {'total': 0, 'max_depth': 0, 'items': [], 'truncated': False},
            'cycle_group': [],
            'affected_components': {},
            'coverage': {
                'dependents_inspected': 0,
                'dependents_total': 0,
                'graph_nodes': len(self.graph),
                'uninspected_source_files': self._uninspected_sources,
            },
            'limitations': [
                'No resolved import touches this file in the inspected set.' if known else 'Path is not part of this scan.',
                'Absence from the graph is not evidence that nothing imports it.',
            ],
        }
