import random

import pytest

from backend.analysis.graph.digraph import (
    DiGraph, bfs, condense, longest_path_layers, order_within_layers, shortest_path, strongly_connected_components,
    transitive_dependent_counts,
)
from backend.analysis.graph.impact import ImpactAnalyzer


def names(graph, groups):
    return [[graph.names[i] for i in group] for group in groups]


def reachable(graph, start):
    seen = {start}
    stack = [start]
    while stack:
        node = stack.pop()
        for target in graph.forward[node]:
            if target not in seen:
                seen.add(target)
                stack.append(target)
    return seen


def test_empty_and_single_node_graphs():
    empty = DiGraph([], [])
    assert strongly_connected_components(empty) == []
    condensation = condense(empty)
    assert condensation.topological == [] and longest_path_layers(condensation) == []
    single = DiGraph(['a.py'], [])
    assert strongly_connected_components(single) == [[0]]
    assert transitive_dependent_counts(single, condense(single)) == [0]


def test_cycles_self_loops_and_disconnected_components():
    graph = DiGraph(['lonely'], [('a', 'b'), ('b', 'c'), ('c', 'a'), ('c', 'd'), ('e', 'd'), ('f', 'f')])
    components = strongly_connected_components(graph)
    assert sorted(names(graph, components)) == [['a', 'b', 'c'], ['d'], ['e'], ['f'], ['lonely']]
    assert graph.has_self_loop(graph.index['f'])
    condensation = condense(graph, components)
    assert len(condensation.cyclic_components) == 2
    counts = dict(zip(graph.names, transitive_dependent_counts(graph, condensation)))
    assert counts == {'a': 2, 'b': 2, 'c': 2, 'd': 4, 'e': 0, 'f': 0, 'lonely': 0}


def test_tarjan_emits_reverse_topological_order():
    graph = DiGraph([], [('top', 'mid'), ('mid', 'leaf')])
    assert names(graph, strongly_connected_components(graph)) == [['leaf'], ['mid'], ['top']]


def test_long_chain_does_not_hit_the_recursion_limit():
    n = 50_000
    graph = DiGraph([], [(f'm{i:06d}', f'm{i + 1:06d}') for i in range(n)] + [(f'm{n:06d}', 'm000000')])
    components = strongly_connected_components(graph)
    assert len(components) == 1 and len(components[0]) == n + 1
    assert len(bfs(graph.reverse, 0)) == n


@pytest.mark.parametrize('seed', range(25))
def test_random_graphs_match_brute_force(seed):
    rng = random.Random(seed)
    size = rng.randint(1, 30)
    nodes = [f'n{i:02d}' for i in range(size)]
    edges = [(rng.choice(nodes), rng.choice(nodes)) for _ in range(rng.randint(0, size * 3))]
    graph = DiGraph(nodes, edges)
    components = strongly_connected_components(graph)

    # Same component iff mutually reachable.
    reach = [reachable(graph, i) for i in range(len(graph))]
    component_of = {member: index for index, group in enumerate(components) for member in group}
    for u in range(len(graph)):
        for v in range(len(graph)):
            assert (component_of[u] == component_of[v]) == (v in reach[u] and u in reach[v])

    condensation = condense(graph, components)
    position = {c: i for i, c in enumerate(condensation.topological)}
    layers = longest_path_layers(condensation)
    for source, targets in enumerate(condensation.forward):
        for target in targets:
            assert position[source] < position[target]  # importer before imported
            assert layers[source] > layers[target]      # every edge points down

    counts = transitive_dependent_counts(graph, condensation)
    for v in range(len(graph)):
        brute = sum(1 for u in range(len(graph)) if u != v and v in reach[u])
        assert counts[v] == brute

    order = order_within_layers(condensation, layers)
    for level in set(layers):
        positions = sorted(order[c] for c in range(len(layers)) if layers[c] == level)
        assert positions == list(range(len(positions)))


def test_output_does_not_depend_on_input_order():
    edges = [(f'm{random.Random(1).randint(0, 40)}', f'm{i}') for i in range(80)] + [('m3', 'm1'), ('m1', 'm3')]
    baseline = None
    for seed in range(5):
        shuffled = edges[:]
        random.Random(seed).shuffle(shuffled)
        graph = DiGraph([], shuffled)
        condensation = condense(graph)
        layers = longest_path_layers(condensation)
        snapshot = (graph.names, graph.forward, condensation.members, condensation.topological, layers,
                    order_within_layers(condensation, layers))
        baseline = baseline or snapshot
        assert snapshot == baseline


def test_shortest_path_is_lexicographically_smallest():
    graph = DiGraph([], [('a', 'c'), ('a', 'b'), ('b', 'd'), ('c', 'd')])
    path = shortest_path(graph.forward, graph.index['a'], graph.index['d'])
    assert [graph.names[i] for i in path] == ['a', 'b', 'd']
    assert shortest_path(graph.forward, graph.index['d'], graph.index['a']) is None


def _payload(edges, inspected):
    nodes = sorted({n for edge in edges for n in edge} | set(inspected))
    return (
        {'nodes': [{'id': n} for n in nodes], 'edges': [{'source': s, 'target': t, 'kinds': ['from']} for s, t in edges]},
        [{'path': n, 'role': 'api' if 'api' in n else 'core', 'inspected': n in inspected, 'source': True} for n in nodes] + [{'path': 'other.py', 'source': True}],
    )


def test_impact_query():
    edges = [('api/a.py', 'core/b.py'), ('api/c.py', 'core/b.py'), ('core/b.py', 'core/d.py'), ('core/d.py', 'core/b.py'), ('web/e.py', 'api/a.py')]
    payload, files = _payload(edges, {'api/a.py', 'api/c.py', 'core/b.py', 'core/d.py', 'web/e.py'})
    analyzer = ImpactAnalyzer(payload, files, {})
    report = analyzer.query('core/b.py')
    assert [d['path'] for d in report['direct_dependents']] == ['api/a.py', 'api/c.py', 'core/d.py']
    assert [d['path'] for d in report['direct_dependencies']] == ['core/d.py']
    assert report['transitive_dependents']['total'] == 4
    assert [i['path'] for i in report['transitive_dependents']['items']] == ['api/a.py', 'api/c.py', 'core/d.py', 'web/e.py']
    assert report['transitive_dependents']['max_depth'] == 2
    assert report['cycle_group'] == ['core/b.py', 'core/d.py']
    assert report['affected_components'] == {'api': 2, 'core': 2}
    assert report['coverage']['uninspected_source_files'] == 1
    assert any('do not show that code runs' in note for note in report['limitations'])
    assert analyzer.query('core/b.py') is report  # memoised per scan
    limited = analyzer.query('core/b.py', limit=1)
    assert limited['transitive_dependents']['truncated'] and len(limited['transitive_dependents']['items']) == 1


def test_impact_for_unknown_and_isolated_paths():
    payload, files = _payload([('a.py', 'b.py')], {'a.py'})
    analyzer = ImpactAnalyzer(payload, files, {'tree_truncated': True})
    assert not analyzer.query('missing.py')['in_graph']
    leaf = analyzer.query('b.py')
    assert not leaf['inspected'] and any('not inspected' in n for n in leaf['limitations'])
    assert any('truncated' in n for n in leaf['limitations'])
