"""Shape-specific exact-reachability benchmark. No network or customer data."""
from __future__ import annotations

import json
import platform
import random
import statistics
import time
import tracemalloc
from pathlib import Path

from backend.analysis.graph.digraph import DiGraph, condense, strongly_connected_components, transitive_dependent_counts, reachability_batch_width


def shapes(n):
    rng = random.Random(0xC0FFEE)
    chain = [(str(i), str(i+1)) for i in range(n-1)]
    yield 'sparse DAG', [(str(i), str(j)) for i in range(n) for j in rng.sample(range(i+1, n), min(3, n-i-1))]
    yield 'long chain', chain
    yield 'disconnected', []
    yield 'one large SCC', chain + [(str(n-1), '0')]
    yield 'many small SCCs', [(str(i), str(i//5*5+(i+1)%5)) for i in range(n)] + [(str(i), str(i+5)) for i in range(0, n-5, 5)]


def measure(fn, repeats=3):
    values=[]
    for _ in range(repeats):
        start=time.perf_counter(); fn(); values.append((time.perf_counter()-start)*1000)
    tracemalloc.start(); fn(); _, peak=tracemalloc.get_traced_memory(); tracemalloc.stop()
    return {'median_ms':round(statistics.median(values),3), 'peak_mib':round(peak/2**20,3)}


def main():
    results=[]
    for n in (1000, 10000):
        names=[str(i) for i in range(n)]
        for shape, edges in shapes(n):
            graph=DiGraph(names, edges); dag=condense(graph)
            dense=transitive_dependent_counts(graph,dag,memory_budget=512*2**20)
            bounded=transitive_dependent_counts(graph,dag,memory_budget=4*2**20)
            assert dense==bounded
            results.append({'shape':shape, 'nodes':n,'edges':graph.edge_count,'components':len(dag.members),
              'scc':measure(lambda:strongly_connected_components(graph)),
              'default':measure(lambda:transitive_dependent_counts(graph,dag)),
              'bounded':measure(lambda:transitive_dependent_counts(graph,dag,memory_budget=4*2**20)),
              'bounded_width':reachability_batch_width(n,len(dag.members),4*2**20)})
    cpu=next((s.split(':',1)[1].strip() for s in Path('/proc/cpuinfo').read_text().splitlines() if s.startswith('model name')),platform.processor()) if Path('/proc/cpuinfo').exists() else platform.processor()
    path=Path(__file__).parent/'results/v05_shapes.json'; path.write_text(json.dumps({'python':platform.python_version(),'platform':platform.platform(),'cpu':cpu,'runs':3,'seed':'0xC0FFEE','results':results},indent=2)+'\n')
    print(path)

if __name__=='__main__': main()
