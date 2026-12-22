# Algorithms

Each section states the problem, why something simpler was not enough, the
cost, the limits and a small worked example. Numbers quoted here come from
`BENCHMARKS.md`.

Notation: V modules, E import edges, C strongly connected components, n
files in the tree, k files selected for inspection.

---

## 1. Iterative Tarjan for strongly connected components

`backend/analysis/graph/digraph.py: strongly_connected_components`

**Problem.** Find groups of modules that import each other directly or
indirectly (import cycles). Cycles matter for review because a change to any
member can reach every other member, and because they block a clean layering.

**Why not something simpler.** Detecting *that* a cycle exists needs only a
DFS with colours, but the workbench needs the *groups*, so it can draw them and
condense them. Kosaraju also finds SCCs in O(V + E) but needs the reverse graph
and two passes; Tarjan needs one pass and gives a useful output order for free.
A recursive implementation is the textbook form, but CPython's default
recursion limit (1,000 frames) is exceeded by an ordinary import chain; the
test suite runs a 50,001-module cycle.

**How.** Depth-first search with an explicit stack of `(node, next neighbour
position)` frames. Each node gets a discovery index and a low-link (the lowest
index reachable through tree edges plus one back edge to a node still on the
component stack). When a node's low-link equals its own index, everything above
it on the component stack is one SCC.

**Invariants.**
- Node ids are assigned in lexicographic order of path, and adjacency lists are
  sorted, so the DFS visits nodes in the same order on every run, whatever the
  input order or Python hash seed.
- Components are emitted in reverse topological order of the condensation: if
  an edge leaves component A for component B, B is emitted first.

**Cost.** The DFS is O(V + E) time and O(V) extra space; sorting members costs O(sum k_i log k_i) additional time. Graph construction separately sorts names and adjacency lists. 50,000 modules / 183,894 edges:
114 ms in CPython on the benchmark machine.

**Worked example.** Edges `a→b, b→c, c→a, c→d, e→d`. DFS from `a` reaches
`b`, `c`, then `d`. `d` has no exits: its low-link equals its index, so `{d}`
is emitted. Back at `c`, the edge to `a` (on the stack) lowers `c`'s low-link
to `a`'s index; the low-link propagates to `b` and `a`. At `a`, low equals
index: `{a, b, c}` is emitted. Then `{e}`. Output: `[d], [a, b, c], [e]`.

**Limits.** The algorithm is exact for the graph it is given. The graph itself
only contains edges from inspected files (see §6).

---

## 2. Condensation and deterministic topological order

`condense`

**Problem.** Lay out and reason about the graph despite cycles.

**How.** Contract each SCC to a single vertex. The result is always acyclic,
which the code asserts. Component ids are assigned by smallest member id, so
they do not depend on DFS order. A topological order (importers before the
modules they import) comes from Kahn's algorithm with a min-heap of ready
components: among components that are ready at the same time, the smallest id
goes first.

**Why a heap.** A plain queue gives *a* valid order, but which one depends on
insertion order. The heap makes ties deterministic at an extra O(C log C).

**Cost.** O(V + E + C log C + E_c log E_c) time including deterministic sorting (in addition to SCC discovery); O(V + C + E_c) space. A singleton with a self-edge is cyclic.

---

## 3. Layered layout: longest-path layering and barycentre ordering

`longest_path_layers`, `order_within_layers`

**Problem.** Draw a dependency graph that can be read: every arrow should point
in one direction, and arrows should cross as little as practical.

**Why not a force-directed layout.** Force layouts are non-deterministic unless
seeded, do not encode direction, and the v0.3 radial "topology" showed what
happens when position carries no meaning. A layered (Sugiyama-style) layout
makes position meaningful: a module sits above everything it imports.

**How.**
1. Layer per component: `layer = 0` if it imports nothing inside the graph,
   otherwise `1 + max(layer of what it imports)`. Computed in reverse
   topological order in O(C + E_c). Every condensed edge therefore points to a
   strictly lower layer. The Oracle view rechecks this on the client.
2. Order inside each layer with the barycentre heuristic: four sweeps that sort
   each layer by the mean position of neighbours in the adjacent layer, ties
   broken by current position.
3. Members of one SCC share a layer and are spread inside it by name.

**Trade-off.** Edges that span several layers are not split into dummy nodes,
which a full Sugiyama implementation would do. That keeps the step at
O(sweeps × (C log C + E_c)) and the code short, at the cost of some extra
crossings on long edges. Crossing minimisation is NP-hard in general; the
heuristic is a deliberate approximation.

**Worked example.** `app → routes → db`, `app → db`. Layers: `db` 0,
`routes` 1 (imports `db`), `app` 2 (max of 1 and 0, plus 1). `app→db` spans
two layers and is drawn as one long curve.

---

## 4. Transitive dependent counts with bitset dynamic programming

`transitive_dependent_counts`

**Problem.** For every module, how many modules import it directly or
transitively. This replaces v0.3's `blast_radius`, which was a hand-tuned
formula of risk, size and import count presented as a structural measure.

**Why not BFS per node.** V reverse traversals cost O(V · (V + E)). At 10,000
modules that took 49.7 s in the benchmark; the bitset version took 10.7 ms.

**How.** Over the condensation in topological order (importers first):

    D[c] = members(c)  |  OR over components p that import c of D[p]

`D[c]` is a Python `int` used as a bitset over node ids, so each OR runs in C
over machine words. A module's count is `popcount(D[c]) − 1` (a module is not
its own dependent; the other members of its cycle are).

**Cost and memory.** Unbatched DP uses O((V + E_c) · ceil(V/w)) word operations
and O(C · ceil(V/w)) words for closure. v0.5 processes consecutive ranges of B
module ids: accumulate popcounts for each component across batches. A conservative
bound is O(ceil(V/B) · (V + C + E_c) · ceil(B/w)) word operations and
O(C · ceil(B/w) + C + V) auxiliary words, excluding graph storage. The budget
estimates closure allocation, not total process memory. If even a minimal bitset
batch cannot fit, exact reverse traversal per SCC uses linear auxiliary storage
and up to O(C · (C + E_c) + V) time. No sampling or approximation is used.
See the v0.5 shape suite in BENCHMARKS.md; the 173 MB figure was historical v0.4.

**Worked example.** `a→b, b→c, c→a, c→d, e→d`. Components in topological
order: `{a,b,c}`, `{e}`, `{d}` (any order of the first two). `D[{a,b,c}] =
{a,b,c}`, `D[{e}] = {e}`, `D[{d}] = {d} ∪ D[{a,b,c}] ∪ D[{e}]`. Counts:
`a, b, c` → 2 each, `d` → 4, `e` → 0.

---

## 5. Budgeted source selection: lazy greedy over a max-heap

`backend/ingestion/selection.py`

**Problem.** Choose which files to download and parse when the GitHub API
allows 60 requests per hour without a token and a scan has a byte budget.
Files differ in review value and overlap: thirty migration files in one
directory say less than thirty files spread over the codebase.

**Why not "sort by score, take the top k" (v0.3).** It ignores redundancy,
and it skipped any file that overflowed the byte budget without trying smaller
ones. Exact optimisation is a knapsack variant and pointless for a heuristic
value.

**How.**
- Each file gets an integer value: base 10; entry point +90; sensitive path
  words +60; auth/admin role +55; api/database/external role +40; parsed
  language (Python, JS, TS) +25 because only those contribute graph edges;
  test files −40; files over 64 KB lose one point per extra 8 KB.
- Values sit in a max-heap keyed by `(−value, path)`. Each file already taken
  from a directory multiplies the value of the next by 0.85 (integer
  arithmetic). Because values only decrease, a popped entry whose directory
  count changed since it was pushed is recomputed and pushed back (lazy
  greedy, the standard technique for diminishing-returns objectives).
- A file is taken if it fits the remaining byte budget; otherwise the next one
  is tried, so smaller files can fill the remainder.
- Identical blob SHAs retain distinct paths; download and parse work is shared
  by SHA and language. Import resolution runs separately for each path.
- Small `tsconfig.json` / `jsconfig.json` files are selected first because
  they change how imports resolve.

**Invariants.** The selection depends only on the tree and the budget. The
parse cache decides which selected files need a download, never which files are
selected, so two scans of the same commit inspect the same files and produce
the same report (tested byte for byte, excluding timings).

**Cost.** O((n + r) log n) heap operations where r is the number of stale
entries reinserted. Repeated directory-weight changes can cause repeated
reinsertion; r is at most O(nk) for k accepted files, excluding integer arithmetic
cost. The heuristic is not an exact knapsack optimiser.

---

## 6. Import resolution

`backend/analysis/resolve.py`

Resolution runs after parsing, because parse results are cached by content
and must not depend on the file's path.

- Python relative imports follow package levels; `from pkg import a, b`
  resolves `a` and `b` as submodules when such files exist, otherwise to the
  package. Absolute imports try the repository root first (*exact*), then a
  suffix index of every module path, choosing the candidate that shares the
  longest directory prefix with the importer (*suffix*). This handles projects
  run from a subdirectory. Standard-library names never resolve by suffix, so
  a local `logging.py` does not capture `import logging`.
- JS/TS relative specifiers try the exact path, the `.js → .ts` mapping used by
  TypeScript ESM, the usual extensions, then `index.*`. `tsconfig`/`jsconfig`
  `paths` and `baseUrl` are applied from the nearest config (*alias*);
  `extends` is not followed. Comments and trailing commas in tsconfig are
  handled.
- Every edge records how it was resolved, and the UI shows it.

**Limits.** Dynamic imports with computed specifiers, `sys.path` manipulation,
Python namespace packages without `__init__.py` at the root, monorepo package
names (`@company/lib` resolving to a workspace) and imports in languages other
than Python and JS/TS are not resolved. Edges exist only from inspected files.

---

## 7. Parsing: Python AST and a JS/TS lexer

`backend/analysis/parsers/`

**Python.** `ast.parse` from the standard library. Working on the tree means
strings, comments and docstrings never produce findings, keyword arguments are
read exactly (`shell=True`, `Loader=SafeLoader`), SQL built with f-strings,
`%`, `+` or `.format()` is distinguished from parameterised calls, and import
aliases are followed (`from subprocess import run as sh` then
`sh(cmd, shell=True)`). A file that does not parse falls back to the pattern
scanner and is labelled as such.

**JavaScript / TypeScript.** A single-pass lexer that classifies identifiers,
strings, template literals (with nested `${}` expressions, tracked on a stack),
regular-expression literals (decided by the previous significant token),
comments and punctuation. Extraction rules then work on tokens: every import
form (static, `import type`, side-effect, re-export, `require`, dynamic
`import()`), top-level declarations, Express-style and NestJS route
registrations, Next.js route handlers, and calls to known sinks.

**Why not Tree-sitter or esprima.** Both were evaluated. Tree-sitter needs a
native extension plus grammar packages per language and version pinning
between them; esprima needs Node in the backend or an unmaintained Python port,
and neither handles TypeScript and JSX together without extra grammars. The
facts NOESIS extracts are all visible at token level once literals and
comments are classified correctly, which was the actual defect in v0.3.
The lexer is about 250 lines with tests.

**Known lexer limits.** An apostrophe in JSX text opens a string that the lexer
closes at the end of the line, so damage stays on that line. Class methods are
not listed as symbols. Type-level constructs beyond declarations and
`import type` are ignored.

**Signal cap.** At most eight signals per category per file are kept; the
number dropped is reported. Without a cap a generated file can fill the
evidence table.

---

## 8. Inverted index with prefix search

`backend/analysis/indexing/search.py`

**Problem.** Interactive search over file paths, symbols, routes and evidence
titles, with prefix matching (`getus` finds `getUserById`).

**How.** Text is split into identifier words (camelCase, snake_case, path
separators) plus the full lower-cased identifier. Two posting maps (name
tokens and path/detail tokens) map each token to an ascending list of document
ids. The vocabulary is a sorted list, so all tokens with prefix `t` lie in
`[t, successor(t))` and are found with two binary searches. Query terms are
ANDed, smallest posting set first. Scores: name exact 4, name prefix 3,
path/detail exact 2, path/detail prefix 1; ties break on kind, path and line,
so results are deterministic. Terms shorter than two characters match whole
tokens only.

**Measured.** At 10,000 files (60,000 documents) the median query takes 5.2
ms against 17.7 ms for a substring scan over the same documents; the index costs
0.70 s and 18.6 MB to build. At 50,000 files the gap narrows (56 ms against 106
ms) because short prefixes union large posting lists. At 1,000 files both are under 2 ms and the index is
not needed for speed; it is kept because ranking by token class needs it.

**Limits.** Infix matches inside a word (`byid` in `getUserById`) are not
found.

---

## 9. Squarified treemap

`frontend/src/lib/squarify.ts`

**Problem.** Show where the bytes are. v0.3 used flexbox with `flex-basis`
clamped between 7.5% and 34%, so areas were not proportional to anything.

**How.** Bruls, Huizing and van Wijk (2000). Items sorted by size descending
are laid in rows along the shorter side of the remaining rectangle; an item
joins the current row while the row's worst aspect ratio improves. Directories
are laid out recursively in the area their bytes earn.

**Invariant.** Every leaf's area equals `size / total × container area`
before pixel rounding. No padding is carved out for directories; their borders
are drawn on top of the leaves, so proportionality holds across the whole
tree. Tests check proportionality to 1e-9 relative error, coverage, absence of
overlap, zero-byte and non-finite inputs, and a 10⁹:1 size ratio.

**Rounding.** Drawing on a canvas rounds each edge to the device pixel grid,
so a rectangle's drawn area can differ from its exact area by up to about half
its perimeter in pixels. Zero-byte files have zero area and are counted in the
legend instead.

---

## 10. Retry policy with deterministic jitter

`backend/ingestion/github.py: classify_response, backoff_delay`

Transient failures (5xx, 429, connection errors) back off exponentially from
0.5 s, capped at 8 s, with jitter in the upper half of the interval. The
jitter comes from `random.Random(f'{0xC0FFEE}:{url}:{attempt}')`: different
URLs get different delays (so concurrent requests do not retry in lockstep)
and a given test reproduces exactly. A primary rate limit
(`X-RateLimit-Remaining: 0`) is waited out only if the reset is within
`NOESIS_MAX_RATE_LIMIT_WAIT` (30 s); otherwise the scan reports the limit, and
during blob download the remaining files are recorded as skipped and the report
is marked partial. `Retry-After` is honoured the same way. Every wait checks the
scan's cancel flag.

---

## 11. Virtualised lists

`frontend/src/lib/virtual.ts`

Fixed-height windowing: only rows intersecting the viewport, plus six rows of
overscan, are in the DOM. Used for the file tree, evidence table and module
list. At 50,000 files a naive tree builds 100,020 elements in 1.33 s; the
windowed tree holds 50 elements and a scroll to a new position renders in 1.9
ms (see `BENCHMARKS.md`).

## v0.5 evidence comparison

Evidence is grouped by fingerprint and matched as a multiset in line order.
Repeated statements are counted, but identical occurrences cannot always be
tracked uniquely across edits. Unmatched old evidence is unverified when the
new file was not fully inspected; absence from a complete inspection is only
"no longer observed", not proof that a vulnerability was fixed. Truncated trees
and dropped evidence also limit conclusions.

The JS/TS lexer received additional regression coverage for type imports,
re-exports, regexes, optional chaining and nested template literals. A proper
Tree-sitter grammar or TypeScript compiler AST would improve syntactic coverage,
but integrating and validating either was deferred; no new parser benchmark
or full semantic-analysis claim is made.
