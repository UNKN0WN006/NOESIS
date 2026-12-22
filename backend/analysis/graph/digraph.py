"""Directed module graph with the algorithms the workbench needs.

Representation: nodes are interned to dense integers in lexicographic order of
their names, so sorting adjacency by integer id is the same as sorting by
name. Every traversal visits neighbours in that order, which is what makes
output reproducible across runs and Python hash seeds.

    forward[u]  = sorted ids v with an edge u -> v   (u imports v)
    reverse[v]  = sorted ids u with an edge u -> v   (v is imported by u)

Space O(V + E). Construction O(V log V + E log E) for the sorts.

Cycles are legal. Infinite traversals are not: every walk keeps a visited set.
"""

from __future__ import annotations

import heapq
from collections import deque
from dataclasses import dataclass
from typing import Iterable, Sequence


class DiGraph:
    __slots__ = ('names', 'index', 'forward', 'reverse', 'edge_count')

    def __init__(self, names: Iterable[str], edges: Iterable[tuple[str, str]]):
        edge_list = list(edges)
        all_names = set(names)
        for source, target in edge_list:
            all_names.add(source)
            all_names.add(target)
        self.names: list[str] = sorted(all_names)
        self.index: dict[str, int] = {name: i for i, name in enumerate(self.names)}
        forward_sets: list[set[int]] = [set() for _ in self.names]
        for source, target in edge_list:
            forward_sets[self.index[source]].add(self.index[target])
        self.forward: list[list[int]] = [sorted(targets) for targets in forward_sets]
        reverse_lists: list[list[int]] = [[] for _ in self.names]
        # Iterating sources in ascending order appends in ascending order, so
        # reverse lists come out sorted without a second sort.
        for source, targets in enumerate(self.forward):
            for target in targets:
                reverse_lists[target].append(source)
        self.reverse = reverse_lists
        self.edge_count = sum(len(targets) for targets in self.forward)

    def __len__(self) -> int:
        return len(self.names)

    def has_self_loop(self, node: int) -> bool:
        return node in self.forward[node]


def strongly_connected_components(graph: DiGraph) -> list[list[int]]:
    """Tarjan's DFS is O(V + E); sorting members adds O(sum(k log k)). O(V) extra space.

    Recursion would overflow Python's default stack on a long import chain
    (a 1,000-module chain is enough), so the DFS keeps its own stack of
    (node, next-neighbour-position) frames.

    Components are returned in the order Tarjan completes them, which is a
    reverse topological order of the condensation: if u -> v crosses
    components, v's component is emitted first. Members are sorted.
    """
    n = len(graph)
    forward = graph.forward
    unvisited = -1
    order = [unvisited] * n      # discovery index
    low = [0] * n                # lowest discovery index reachable
    on_stack = [False] * n
    stack: list[int] = []
    components: list[list[int]] = []
    counter = 0

    for root in range(n):
        if order[root] != unvisited:
            continue
        frames: list[tuple[int, int]] = [(root, 0)]
        order[root] = low[root] = counter
        counter += 1
        stack.append(root)
        on_stack[root] = True
        while frames:
            node, position = frames[-1]
            targets = forward[node]
            if position < len(targets):
                frames[-1] = (node, position + 1)
                target = targets[position]
                if order[target] == unvisited:
                    order[target] = low[target] = counter
                    counter += 1
                    stack.append(target)
                    on_stack[target] = True
                    frames.append((target, 0))
                elif on_stack[target]:
                    low[node] = min(low[node], order[target])
                continue
            frames.pop()
            if frames:
                parent = frames[-1][0]
                low[parent] = min(low[parent], low[node])
            if low[node] == order[node]:
                component: list[int] = []
                while True:
                    member = stack.pop()
                    on_stack[member] = False
                    component.append(member)
                    if member == node:
                        break
                component.sort()
                components.append(component)
    return components


@dataclass
class Condensation:
    """The DAG obtained by contracting each strongly connected component."""

    component_of: list[int]          # node id -> component id
    members: list[list[int]]         # component id -> sorted node ids
    forward: list[list[int]]         # component DAG adjacency, sorted
    reverse: list[list[int]]
    topological: list[int]           # importers before the modules they import

    self_loops: frozenset[int] = frozenset()

    @property
    def cyclic_components(self) -> list[int]:
        return [c for c, members in enumerate(self.members) if len(members) > 1 or c in self.self_loops]


def condense(graph: DiGraph, components: Sequence[list[int]] | None = None) -> Condensation:
    """Contract SCCs and order the result. O(V + E + C log C + E_c log E_c), excluding SCC discovery.

    Component ids are assigned by smallest member id, which is independent of
    the DFS order Tarjan happened to use.
    """
    components = list(components if components is not None else strongly_connected_components(graph))
    components.sort(key=lambda members: members[0])
    component_of = [0] * len(graph)
    for component_id, members in enumerate(components):
        for member in members:
            component_of[member] = component_id

    count = len(components)
    forward_sets: list[set[int]] = [set() for _ in range(count)]
    for source, targets in enumerate(graph.forward):
        source_component = component_of[source]
        for target in targets:
            target_component = component_of[target]
            if target_component != source_component:
                forward_sets[source_component].add(target_component)
    forward = [sorted(targets) for targets in forward_sets]
    reverse: list[list[int]] = [[] for _ in range(count)]
    for source, targets in enumerate(forward):
        for target in targets:
            reverse[target].append(source)

    # Kahn's algorithm with a min-heap: among ready components, take the
    # smallest id. O(C log C + E_c); the heap is what makes ties stable.
    indegree = [len(sources) for sources in reverse]
    ready = [c for c in range(count) if indegree[c] == 0]
    heapq.heapify(ready)
    topological: list[int] = []
    while ready:
        component = heapq.heappop(ready)
        topological.append(component)
        for target in forward[component]:
            indegree[target] -= 1
            if indegree[target] == 0:
                heapq.heappush(ready, target)
    # Invariant: the condensation of any digraph is acyclic.
    assert len(topological) == count, 'condensation contains a cycle'
    return Condensation(component_of, components, forward, reverse, topological,
                        frozenset(component_of[i] for i in range(len(graph)) if graph.has_self_loop(i)))


def longest_path_layers(condensation: Condensation) -> list[int]:
    """Layer per component: 0 for modules that import nothing (inside the
    graph), otherwise 1 + the highest layer among what it imports.

    Processing in reverse topological order guarantees every dependency is
    layered first. O(C + E_c).
    """
    layer = [0] * len(condensation.members)
    for component in reversed(condensation.topological):
        targets = condensation.forward[component]
        if targets:
            layer[component] = 1 + max(layer[target] for target in targets)
    return layer


def order_within_layers(condensation: Condensation, layer: list[int], sweeps: int = 4) -> list[int]:
    """Barycentre heuristic for crossing reduction (Sugiyama step 3).

    Returns a position per component inside its layer. Initial order is by
    component id (lexicographic by first member). Each sweep sorts a layer by
    the mean position of its neighbours in the adjacent layer, ties broken by
    current position, so the result is deterministic. Edges spanning more
    than one layer are not split into dummy nodes; this keeps the layout
    O(sweeps * (C log C + E_c)) at the cost of some extra crossings.
    """
    layers: dict[int, list[int]] = {}
    for component, level in enumerate(layer):
        layers.setdefault(level, []).append(component)
    position = [0] * len(layer)
    for members in layers.values():
        for index, component in enumerate(members):
            position[component] = index

    levels = sorted(layers)
    for sweep in range(sweeps):
        # Alternate: order each layer by the modules it imports (which sit in
        # lower layers), then by the modules importing it.
        by_imports = sweep % 2 == 0
        sequence = levels[1:] if by_imports else list(reversed(levels[:-1]))
        for level in sequence:
            members = layers[level]
            def barycentre(component: int) -> tuple[float, int]:
                neighbours = condensation.forward[component] if by_imports else condensation.reverse[component]
                if not neighbours:
                    return (float(position[component]), position[component])
                return (sum(position[n] for n in neighbours) / len(neighbours), position[component])
            members.sort(key=barycentre)
            for index, component in enumerate(members):
                position[component] = index
    return position


def reachability_batch_width(nodes: int, components: int, memory_budget: int) -> int:
    """Conservative closure allocation estimate, not an RSS limit."""
    import sys
    if not nodes or not components:
        return nodes
    # Reserve the pointer, integer header, accumulation count and temporary OR.
    overhead = 2 * (sys.getsizeof(0) + 8)
    digits = (memory_budget // max(1, 2 * components) - overhead) // sys.int_info.sizeof_digit
    return min(nodes, max(0, digits * sys.int_info.bits_per_digit))


def transitive_dependent_counts(graph: DiGraph, condensation: Condensation, *, memory_budget: int = 32 * 1024 * 1024) -> list[int]:
    """Exact closure counts, with a configurable bound on bitset storage.

    Each batch represents a disjoint range of original node IDs. Summing its
    popcounts counts each dependent exactly once. If even a word per SCC does
    not fit, traverse the reverse condensation instead (linear extra space).
    """
    n = len(graph)
    count = len(condensation.members)
    if not n:
        return []
    width = reachability_batch_width(n, count, memory_budget)
    totals = [0] * count
    if width == 0:
        for component, members in enumerate(condensation.members):
            seen = {component}
            pending = [component]
            weight = len(members)
            while pending:
                for parent in condensation.reverse[pending.pop()]:
                    if parent not in seen:
                        seen.add(parent)
                        pending.append(parent)
                        weight += len(condensation.members[parent])
            totals[component] = weight
    else:
        for start in range(0, n, width):
            bits = [0] * count
            for member in range(start, min(start + width, n)):
                bits[condensation.component_of[member]] |= 1 << (member - start)
            for component in condensation.topological:
                mask = bits[component]
                for importer in condensation.reverse[component]:
                    mask |= bits[importer]
                bits[component] = mask
                totals[component] += mask.bit_count()
    return [totals[condensation.component_of[node]] - 1 for node in range(n)]


def bfs(adjacency: list[list[int]], start: int, max_depth: int | None = None) -> list[tuple[int, int]]:
    """(node, depth) pairs in BFS order, start excluded. O(V + E)."""
    seen = {start}
    queue = deque([(start, 0)])
    out: list[tuple[int, int]] = []
    while queue:
        node, depth = queue.popleft()
        if max_depth is not None and depth >= max_depth:
            continue
        for neighbour in adjacency[node]:
            if neighbour not in seen:
                seen.add(neighbour)
                out.append((neighbour, depth + 1))
                queue.append((neighbour, depth + 1))
    return out


def shortest_path(adjacency: list[list[int]], start: int, goal: int) -> list[int] | None:
    """BFS with parent links; the lexicographically smallest shortest path
    because neighbours are visited in ascending id order."""
    if start == goal:
        return [start]
    parent = {start: start}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        for neighbour in adjacency[node]:
            if neighbour in parent:
                continue
            parent[neighbour] = node
            if neighbour == goal:
                path = [goal]
                while path[-1] != start:
                    path.append(parent[path[-1]])
                return path[::-1]
            queue.append(neighbour)
    return None
