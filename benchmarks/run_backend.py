"""Backend benchmarks. Run from the repository root:

    python -m benchmarks.run_backend [--sizes 100,1000,10000,50000] [--out benchmarks/results/backend.json]

Every number printed is a measurement from this run. Times are medians of
repeated runs (the count is reported); memory is the tracemalloc peak for the
named step, which counts Python allocations only.
"""

from __future__ import annotations

import argparse
import json
import os
import platform
import random
import statistics
import sys
import threading
import time
import tracemalloc
from collections import deque
from pathlib import Path

from backend.analysis.graph.digraph import (
    DiGraph, bfs, condense, longest_path_layers, order_within_layers, strongly_connected_components,
    transitive_dependent_counts,
)
from backend.analysis.graph.impact import ImpactAnalyzer
from backend.analysis.indexing.search import SearchIndex

from .synthetic import SEED, module_graph, python_repository, search_documents


def timed(fn, repeat: int):
    samples = []
    value = None
    for _ in range(repeat):
        started = time.perf_counter()
        value = fn()
        samples.append((time.perf_counter() - started) * 1000)
    return value, statistics.median(samples), repeat


def peak(fn):
    tracemalloc.start()
    tracemalloc.reset_peak()
    value = fn()
    _, top = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    return value, top


def machine() -> dict:
    cpu = platform.processor() or 'unknown'
    try:
        with open('/proc/cpuinfo') as handle:
            cpu = next(line.split(':', 1)[1].strip() for line in handle if line.startswith('model name'))
    except (OSError, StopIteration):
        pass
    memory = None
    try:
        with open('/proc/meminfo') as handle:
            memory = round(int(next(line.split()[1] for line in handle if line.startswith('MemTotal'))) / 1024 / 1024, 1)
    except (OSError, StopIteration):
        pass
    return {'python': sys.version.split()[0], 'platform': platform.platform(), 'cpu': cpu, 'cores': os.cpu_count(), 'memory_gb': memory}


def graph_benchmarks(n: int) -> dict:
    names, edges = module_graph(n)
    repeat = 5 if n <= 10_000 else 3
    graph, build_ms, _ = timed(lambda: DiGraph(names, edges), repeat)
    _, build_peak = peak(lambda: DiGraph(names, edges))
    components, scc_ms, _ = timed(lambda: strongly_connected_components(graph), repeat)
    condensation, condense_ms, _ = timed(lambda: condense(graph, components), repeat)
    layers, layer_ms, _ = timed(lambda: longest_path_layers(condensation), repeat)
    _, order_ms, _ = timed(lambda: order_within_layers(condensation, layers), max(1, repeat // 2))
    counts, bitset_ms, _ = timed(lambda: transitive_dependent_counts(graph, condensation), 1 if n > 10_000 else 3)
    _, bitset_peak = peak(lambda: transitive_dependent_counts(graph, condensation))

    rng = random.Random(SEED)
    starts = [rng.randrange(n) for _ in range(100)]
    started = time.perf_counter()
    for node in starts:
        bfs(graph.reverse, node)
    bfs_ms = (time.perf_counter() - started) * 1000 / len(starts)

    per_node_bfs_ms = None
    if n <= 10_000:
        # Baseline for the all-nodes dependent count: one reverse BFS per node.
        started = time.perf_counter()
        for node in range(n):
            len(bfs(graph.reverse, node))
        per_node_bfs_ms = (time.perf_counter() - started) * 1000

    payload = {'nodes': [{'id': name} for name in names], 'edges': [{'source': s, 'target': t, 'kinds': ['from']} for s, t in edges]}
    analyzer = ImpactAnalyzer(payload, [{'path': name, 'inspected': True, 'source': True} for name in names], {})
    paths = [names[i] for i in starts[:50]]
    started = time.perf_counter()
    for path in paths:
        analyzer.query(path, limit=100)
    cold_ms = (time.perf_counter() - started) * 1000 / len(paths)
    started = time.perf_counter()
    for path in paths:
        analyzer.query(path, limit=100)
    warm_ms = (time.perf_counter() - started) * 1000 / len(paths)

    return {
        'nodes': n, 'edges': len(edges), 'components': len(components),
        'cyclic_components': sum(1 for c in components if len(c) > 1),
        'largest_component': max(len(c) for c in components), 'layers': max(layers) + 1 if layers else 0,
        'mean_dependents': round(sum(counts) / n, 1),
        'build_ms': round(build_ms, 2), 'build_peak_mb': round(build_peak / 2**20, 2),
        'tarjan_ms': round(scc_ms, 2), 'condense_topo_ms': round(condense_ms, 2), 'layering_ms': round(layer_ms, 2),
        'barycentre_4_sweeps_ms': round(order_ms, 2),
        'dependent_counts_bitset_ms': round(bitset_ms, 2), 'dependent_counts_bitset_peak_mb': round(bitset_peak / 2**20, 2),
        'dependent_counts_per_node_bfs_ms': round(per_node_bfs_ms, 2) if per_node_bfs_ms is not None else None,
        'reverse_bfs_mean_ms': round(bfs_ms, 3),
        'impact_query_cold_mean_ms': round(cold_ms, 3), 'impact_query_cached_mean_ms': round(warm_ms, 3),
        'repeats': repeat,
    }


def search_benchmarks(n_files: int) -> dict:
    documents = search_documents(n_files)
    index, build_ms, _ = timed(lambda: SearchIndex(documents), 3)
    _, build_peak = peak(lambda: SearchIndex(documents))
    queries = ['get', 'getus', 'user', 'tok', 'session config', 'mod0001', 'pkg0002 load', 'resolve node', 'inv', 'validate order']
    indexed = []
    linear = []
    for query in queries:
        for _ in range(5):
            started = time.perf_counter()
            index.search(query, limit=100)
            indexed.append((time.perf_counter() - started) * 1000)
        term = query.split()[0]
        started = time.perf_counter()
        index.linear_search(term)
        linear.append((time.perf_counter() - started) * 1000)
    indexed.sort()
    return {
        'files': n_files, 'documents': len(documents), 'vocabulary': len(index.vocabulary),
        'build_ms': round(build_ms, 1), 'build_peak_mb': round(build_peak / 2**20, 1),
        'query_median_ms': round(statistics.median(indexed), 3), 'query_p95_ms': round(indexed[int(len(indexed) * 0.95) - 1], 3),
        'linear_scan_median_ms': round(statistics.median(linear), 3), 'queries': len(indexed),
    }


def pipeline_benchmarks(n_files: int, latency_ms: float) -> dict:
    from backend.config import Settings, SourceBudget
    from backend.ingestion.fixture import FixtureRepo, FixtureTransport
    from backend.persistence.store import Store
    from backend.pipeline import ScanContext, run_scan

    files = python_repository(n_files)

    def delay(url, attempt):
        if latency_ms:
            time.sleep(latency_ms / 1000)
        return None

    transport = FixtureTransport(
        api_base='https://api.github.test',
        repos={('bench', 'repo'): FixtureRepo(refs={'main': {k: v.encode() for k, v in files.items()}})},
        intercept=delay,
    )
    settings = Settings(github_api='https://api.github.test', source_budget=SourceBudget(max_files=n_files, max_bytes=50_000_000, max_file_bytes=200_000))
    store = Store(':memory:')

    def run(scan_id: str):
        store.create_scan(scan_id, 'https://github.com/bench/repo', None, False)
        context = ScanContext(scan_id, 'bench', 'repo', 'https://github.com/bench/repo', None, settings, store, transport, threading.Event(), sleep=lambda s: None)
        before = len(transport.requests)
        started = time.perf_counter()
        result = run_scan(context)
        return (time.perf_counter() - started) * 1000, len(transport.requests) - before, result

    cold_ms, cold_requests, cold = run('cold')
    warm_ms, warm_requests, warm = run('warm')
    return {
        'source_files': cold.coverage.source_files_analyzed, 'graph_edges': cold.coverage.graph_edges,
        'simulated_latency_ms': latency_ms, 'fetch_concurrency': settings.fetch_concurrency,
        'cold_ms': round(cold_ms, 1), 'cold_requests': cold_requests,
        'cached_ms': round(warm_ms, 1), 'cached_requests': warm_requests, 'cached_hits': warm.coverage.cache_hits,
        'parse_ms_cold': cold.diagnostics.get('parse_ms_uncached'),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--sizes', default='100,1000,10000,50000')
    parser.add_argument('--out', default='benchmarks/results/backend.json')
    parser.add_argument('--skip-pipeline', action='store_true')
    args = parser.parse_args()
    sizes = [int(s) for s in args.sizes.split(',') if s]

    report = {'machine': machine(), 'seed': SEED, 'graph': [], 'search': [], 'pipeline': []}
    for n in sizes:
        print(f'graph n={n} ...', flush=True)
        report['graph'].append(graph_benchmarks(n))
        print(json.dumps(report['graph'][-1]), flush=True)
    for n in sizes:
        print(f'search files={n} ...', flush=True)
        report['search'].append(search_benchmarks(n))
        print(json.dumps(report['search'][-1]), flush=True)
    if not args.skip_pipeline:
        for latency in (0.0, 20.0):
            print(f'pipeline latency={latency} ...', flush=True)
            report['pipeline'].append(pipeline_benchmarks(300, latency))
            print(json.dumps(report['pipeline'][-1]), flush=True)
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=2) + '\n')
    print(f'wrote {args.out}')


if __name__ == '__main__':
    main()
