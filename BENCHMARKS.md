# Benchmarks — v0.5

Run `python -m benchmarks.run_v05` from the repository root. Raw output: `benchmarks/results/v05_shapes.json`.

AMD EPYC 9V74 host, five visible CPUs, 4 GiB cgroup memory limit; CPython 3.13.5, Linux 6.18.64 x86_64. Seed 0xC0FFEE. Median of three runs; separate tracemalloc pass records Python allocations only. Graph build and condensation are outside reachability timings. Exact results were checked for equality across budgets.

10,000 modules (1,000-module results also recorded in JSON):

| Shape | Edges | SCC ms | Default ms / MiB | 4 MiB budget ms / MiB |
|---|---:|---:|---:|---:|
| sparse DAG | 29,994 | 10.694 | 26.391 / 8.664 | 48.715 / 1.093 |
| long chain | 9,999 | 5.234 | 11.395 / 13.731 | 23.861 / 2.065 |
| disconnected | 0 | 5.126 | 7.632 / 6.840 | 16.851 / 0.320 |
| one large SCC | 10,000 | 5.621 | 2.117 / 0.388 | 2.809 / 0.388 |
| many small SCCs | 11,999 | 6.928 | 4.306 / 3.050 | 3.974 / 2.010 |

The budget estimates closure storage, not RSS. Lower budgets can trade time for memory without changing results. No live GitHub or browser performance benchmark was rerun for this release.

---

# Benchmarks — historical v0.4 measurements

Every figure below was measured by the scripts in `benchmarks/` on the machine
described here. Raw output: `benchmarks/results/backend.json` and
`benchmarks/results/frontend.json`. Re-run them on your own hardware before
quoting numbers.

## Machine

| | |
| --- | --- |
| CPU | Intel Xeon @ 2.80 GHz, 2 cores (cloud VM) |
| Memory | 7.8 GB |
| OS | Linux 6.18, x86_64, glibc 2.39 |
| Python | 3.13.18 (CPython) |
| Browser | Chromium 158.0.8127.88, headless, software rendering |

## Method

```bash
python -m benchmarks.run_backend            # about 4 minutes; the 10,000-node per-node-BFS baseline dominates
cd frontend && npm run build && cd ..
python -m benchmarks.run_frontend           # about 2 minutes
```

- **Synthetic module graphs** (`benchmarks/synthetic.py`, seed `0xC0FFEE`):
  modules in packages of 25; each module imports 1 to 7 earlier modules, 60%
  from its own package; about 1% of modules add one edge to a later module,
  which creates cycles. This produces one large strongly connected component,
  as real codebases with a few back-imports tend to.
- **Timings** are medians of 5 runs (3 at 50,000 nodes) measured with
  `time.perf_counter`. Memory is the `tracemalloc` peak for the step and counts
  Python allocations only.
- **Search documents**: one document per file plus five symbol names per file
  built from verb/noun combinations; ten query strings, each run five times.
- **Pipeline**: 300 synthetic Python files (299 non-empty) served by the
  in-process fixture transport. Fixture requests have no network latency, so a
  second run adds a fixed 20 ms sleep to every request to approximate one.
  Neither run reflects GitHub's real latency or rate limits.
- **Frontend**: reports are produced by the real pipeline over synthetic
  repositories and served to the built workbench through mocked API routes.
  "Canvas frame" is the time the graph view spends in its draw function after a
  wheel event, read from `data-draw-ms`. The SVG comparison builds the same
  nodes, labels and edges as SVG elements and measures building the scene and
  then setting a transform followed by `getBoundingClientRect()` (style and
  layout, not paint). Headless Chromium rasterises on the CPU, so absolute
  frame times are pessimistic.

## Graph algorithms

| Modules | Edges | SCCs (cyclic) | Largest SCC | Build | Tarjan | Condense + topo | Layers | Barycentre (4 sweeps) |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 337 | 57 (1) | 44 | 0.16 ms | 0.09 ms | 0.09 ms | 0.02 ms | 0.18 ms |
| 1,000 | 3,616 | 395 (2) | 601 | 3.1 ms | 1.2 ms | 0.8 ms | 0.16 ms | 1.1 ms |
| 10,000 | 36,739 | 3,721 (1) | 6,280 | 46 ms | 19 ms | 10 ms | 1.6 ms | 13 ms |
| 50,000 | 183,894 | 19,242 (2) | 30,756 | 359 ms | 114 ms | 72 ms | 12 ms | 101 ms |

Graph construction peaks at 0.07 / 0.73 / 7.7 / 38.9 MB for the four sizes.
Tarjan, condensation and layering grow linearly in V + E, as expected.

### Transitive dependent counts for every module

| Modules | Bitset DP over condensation | Peak memory | One reverse BFS per module |
| ---: | ---: | ---: | ---: |
| 100 | 0.04 ms | 0.01 MB | 1.6 ms |
| 1,000 | 0.29 ms | 0.10 MB | 193 ms |
| 10,000 | 10.7 ms | 6.8 MB | 49,654 ms |
| 50,000 | 283 ms | 173 MB | not run |

The per-node BFS baseline is quadratic; at 10,000 modules it takes about 50
seconds. The bitset version's memory is also quadratic in the worst case (173
MB at 50,000 modules on this graph, where the average module has 30,783
dependents). NOESIS graphs are bounded by the inspection budget, normally a few
hundred to a few thousand modules.

### Dependency-impact queries

| Modules | One reverse BFS (mean of 100) | Impact query, first call (mean of 50) | Same query again (memoised) |
| ---: | ---: | ---: | ---: |
| 100 | 0.015 ms | 0.065 ms | < 0.01 ms |
| 1,000 | 0.19 ms | 0.60 ms | < 0.01 ms |
| 10,000 | 3.9 ms | 14.4 ms | < 0.01 ms |
| 50,000 | 50 ms | 127 ms | < 0.01 ms |

A first version memoised only the reverse BFS inside a query; that saved
25–40%, because the query also runs a forward BFS and builds its response. The
current version memoises whole responses per scan (bounded LRU of 256), which
is safe because a completed scan never changes and the UI re-requests on
re-selection.

## Search

| Files | Documents | Vocabulary | Index build | Index peak | Query median | Query p95 | Substring scan median |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100 | 600 | 671 | 6.3 ms | 0.3 MB | 0.05 ms | 0.10 ms | 0.14 ms |
| 1,000 | 6,000 | 3,736 | 66 ms | 2.2 MB | 0.39 ms | 0.74 ms | 1.65 ms |
| 10,000 | 60,000 | 22,557 | 703 ms | 18.6 MB | 5.2 ms | 10.8 ms | 17.7 ms |
| 50,000 | 300,000 | 105,757 | 3,667 ms | 90.2 MB | 56 ms | 96 ms | 106 ms |

The index is 3 to 4 times faster than a substring scan up to 10,000 files and
under 2 times faster at 50,000, where short prefixes such as `get` union posting
lists covering a large share of all documents. The substring baseline finds
infix matches the index does not, and it cannot rank name matches above path
matches. The index (and the impact graph) is built the first time a scan is searched or
queried for impact, and kept for the eight most recently used scans.

## Pipeline: cold scan against cached scan

| Simulated request latency | Cold | Requests | Cached | Requests | Cache hits |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 0 ms | 534 ms | 302 | 91 ms | 3 | 299 / 299 |
| 20 ms | 1,718 ms | 302 | 163 ms | 3 | 299 / 299 |

The 299 Python files parse in 330 to 430 ms in total. A cached scan makes three
requests (repository, commit, tree) and parses nothing; the remaining time is
import resolution, graph construction and report serialisation. Both runs
produce identical reports apart from timings and cache flags.

## Frontend rendering

| Modules | Edges | Report size | Open report | Canvas frame median / max | SVG build | SVG transform + layout |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 200 | 461 | 0.5 MB | 478 ms | 1.4 / 4.1 ms | 16 ms | 4.3 ms |
| 999 | 2,450 | 2.3 MB | 610 ms | 5.3 / 12.8 ms | 89 ms | 15.9 ms |
| 2,998 | 7,474 | 6.8 MB | 1,552 ms | 9.7 / 26.6 ms | 185 ms | 48.1 ms |

"Open report" is wall time from navigation until the file tree and the first
graph frame are on screen, including fetching and parsing the JSON. The canvas
view stays within a 60 fps frame budget at the median up to about 3,000
modules on this software-rendered browser. The SVG figures exclude paint and
are already slower at every size.

### File tree with 50,010 files

| | Time | DOM elements |
| --- | ---: | ---: |
| Windowed tree, scroll to a new position | 1.9 ms | 50 |
| Rendering every row (two elements per row) | 1,327 ms | 100,020 |

Opening this 10.7 MB report took 2.6 s in total, most of it JSON transfer and
parsing.

## Not measured

- Real GitHub latency, rate limiting and throughput.
- Memory of the backend process as a whole (only tracemalloc peaks of
  individual steps).
- GPU-accelerated browsers.
