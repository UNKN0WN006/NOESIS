# Interview notes

Questions a reviewer could reasonably ask about this codebase, with answers
grounded in the implementation. File references are relative to the repository
root. These are study notes for whoever maintains the project; they describe the
code, not anyone's personal history with it.

## Graph theory

**Why Tarjan and not Kosaraju for import cycles?**
Both are O(V + E). Kosaraju needs the transposed graph and two DFS passes;
Tarjan needs one pass and emits components in reverse topological order of the
condensation, which `condense` can use directly. The reverse graph exists
anyway (for dependents), so memory was not the deciding factor; one pass and
the useful output order were. See `backend/analysis/graph/digraph.py`.

**Why is the DFS iterative? Isn't recursion clearer?**
It is clearer, but CPython's default recursion limit is 1,000 frames, and an
import chain of that length is unremarkable in a large monorepo. Raising the
limit risks a C stack overflow that crashes the interpreter. The iterative
version keeps `(node, next neighbour index)` frames on a list. The test
`test_long_chain_does_not_hit_the_recursion_limit` runs a 50,001-node cycle.

**How do you know the SCC implementation is correct?**
`test_random_graphs_match_brute_force` generates 25 random graphs and checks,
for every pair of nodes, that they share a component exactly when each
reaches the other (brute-force DFS reachability). The same test checks that the
condensation's topological order respects every edge, that every condensed edge
points to a lower layer, and that the bitset dependent counts equal brute-force
counts.

**What is the condensation and why is it always a DAG?**
Contract each SCC to one vertex. A cycle in the contracted graph would make all
components on it mutually reachable, so they would have been one SCC. `condense`
asserts the property after Kahn's algorithm: if the topological order is shorter
than the number of components, there was a cycle.

**How is output made deterministic?**
Node ids are assigned in sorted path order, adjacency lists are sorted, Kahn's
algorithm uses a min-heap, the barycentre sort breaks ties by current position,
and every report list is sorted with a total order. A test compares two scans of
the same commit byte for byte after removing timings and cache flags, and
another shuffles input edges and compares every algorithm's output.

**Why longest-path layering? It can produce wide layers.**
It is O(C + E_c) and guarantees that every edge points downward, which is the
property a reader needs ("everything below this module is something it
imports"). Minimum-width layering (Coffman-Graham) bounds width but is more
complex and still needs crossing reduction afterwards. Wide layers are handled
by pan and zoom. The trade-off is in ALGORITHMS.md §3.

**Why not split long edges with dummy nodes, as Sugiyama does?**
Dummy nodes improve crossing reduction for edges spanning several layers. They
also multiply the node count by roughly the average edge span and complicate
hit testing and drawing. The workbench draws long edges as single curves and
accepts some extra crossings. If crossings became a usability problem, dummy
nodes would be the next step.

**Explain the bitset dependent counts. What does it cost?**
In topological order, `D[c]` is the set of nodes in component `c` OR-ed with
`D[p]` for every component `p` that imports `c`. Python ints are arbitrary
precision, so `|` over two ints is a word-parallel union implemented in C. Unbatched time is O((V + E_c) · ceil(V/w)) word operations and closure
storage O(C · ceil(V/w)) words. v0.5 batches the module id ranges and sums
popcounts; this retains exact results. If a minimal batch cannot fit, it uses
reverse traversal per SCC. The 173 MB peak at 50,000 nodes was a v0.4 result.
On a v0.5 10,000-node chain the 4 MiB closure target reduced measured Python
allocation peak from 13.731 to 2.065 MiB, trading 11.395 ms for 23.861 ms.
The budget is not an RSS guarantee.

**Why might the dependent count be wrong for a real repository?**
Because the graph has edges only from inspected files. An uninspected file that
imports module X contributes nothing. The impact view states the number of
uninspected source files every time it shows a count.

## Static analysis

**What does "syntax-aware" buy over the v0.3 regexes?**
Three classes of error disappear: matches inside strings, comments and
docstrings (`"eval(x)"` was a finding in v0.3); keyword arguments read
approximately (`shell=True` on a different line of a multi-line call); and
aliases (`from subprocess import run as sh`). The AST also distinguishes
`cursor.execute(f"... {x}")` from `cursor.execute("... ?", (x,))`.

**Why a lexer for JavaScript and TypeScript instead of a real parser?**
Tree-sitter needs a native extension and grammar packages per language;
esprima needs Node or an unmaintained Python port, and neither handles TS and
JSX together without more grammars. The facts NOESIS extracts are visible at
token level once literals and comments are classified correctly, which is what
the lexer does. Its known failure mode (JSX text apostrophes) is confined to one
line. See ALGORITHMS.md §7.

**How does the lexer decide whether `/` starts a regular expression?**
By the previous significant token: after an identifier, number, string, `)` or
`]` it is division; after an operator, `(`, `,`, `{`, or keywords like `return`
and `typeof` it starts a regex. JSX closing tags (`</div>`) and self-closing
tags (`/>`) are special-cased. The test
`test_tokenizer_distinguishes_regex_division_and_templates` covers both.

**What does "auth not observed" mean, and why not say "no auth"?**
It means no authentication construct appeared in the inspected entry file.
Protection is often applied by middleware or a router elsewhere, possibly in a
file that was not inspected. Absence of evidence is reported as absence of
evidence, and every view that depends on it says so.

**Why is a review path not an attack path?**
It is built from import edges: the entry file imports, directly or
transitively, a module with sink evidence. That shows the code is referenced,
not that a request to that entry reaches the sink, and not that user input
reaches it unvalidated. The field name `attack_paths` is kept for API
compatibility; the text and UI call them review paths.

**How are secrets detected without flooding the report with placeholders?**
The name must be credential-like by identifier words (so `apiKey` and
`DB_PASSWORD` count, `keyboard`, `max_tokens` and `api_key_header` do not), and
the value must look like a credential: at least 8 characters, at least 5
distinct characters, not a URL or path, not prose, and not containing markers
such as `changeme`, `your`, `example` or `${`. Provider token shapes (GitHub,
AWS, Slack, Stripe and others) count regardless of name. Values are redacted
before they are stored.

## Caching and incremental analysis

**Why key the parse cache by blob SHA?**
A git blob SHA is a hash of content, so it changes exactly when content changes,
and GitHub's tree response provides it for free. A cached file needs no
download, which matters most for unauthenticated scans limited to 60 requests
per hour. Measured on a 300-file synthetic repository: 302 requests cold, 3
warm.

**What invalidates the cache?**
New content (new SHA), a parser or rule change (`PARSER_VERSION` is part of the
key) and LRU eviction beyond `NOESIS_PARSE_CACHE_MAX_ROWS`. A schema change in
the store clears everything.

**Why is import resolution not cached too?**
It depends on the whole file set (does `./util` resolve to `util.ts` or
`util/index.ts`?) and on tsconfig. Caching it would need the tree as part of the
key, which makes every key unique. Resolution for hundreds of files takes a few
milliseconds; not worth the complexity.

**Could the cache change what a report says?**
It could have, and an early version of the rework did: cached files did not
count against the file budget, so a warm cache inspected more files. That
made reports depend on history. Now the cache decides only which selected files
need a download; `test_output_is_reproducible_and_cache_does_not_change_it`
checks this.

**Is a shared parse cache a privacy problem across users?**
An entry is only read for a SHA that appeared in a tree the requester just
fetched with its own credentials. Since the SHA is a content hash, a hit cannot
reveal content the requester could not already read. Stored scan results are a
different matter: anyone who can reach the API can list them, which is why
ARCHITECTURE.md says to run one backend per trust boundary.

## Concurrency

**Why threads and not asyncio for scans?**
The work is a mix of blocking HTTP and CPU-bound parsing. A thread per scan,
plus a small pool for blob downloads, keeps the code synchronous and readable.
Parsing stays on the scan thread because the GIL would serialise it anyway.
Starlette's handlers are async but call blocking store operations through
`run_in_threadpool`.

**How does cancellation work?**
Each scan has a `threading.Event`. The pipeline checks it between stages and
while waiting for downloads; the GitHub client's backoff waits on the same event,
so a cancelled scan does not sleep through a retry. Pending download futures are
cancelled; running ones finish their current request. The scan is recorded as
`cancelled` and `/result` returns 409.

**What happens if the process dies mid-scan?**
The scan row stays `running`. On the next start `recover_interrupted` marks such
rows `failed` with "Interrupted: the backend restarted during this scan". There
is no resume, because a partial download set would need its own consistency
rules.

**Why one SQLite connection behind a lock?**
Writes are small and infrequent (progress, log lines, one result per scan) and
the expected concurrency is a few users. A lock is simpler than a pool and avoids
`database is locked` errors. WAL mode lets the database serve reads while a large
result is written. If write contention appeared, the first step would be batching
log inserts.

**Why is the blob-fetch frontier bounded at twice the pool size?**
Submitting every download at once would make cancellation and rate-limit
handling slower, because already queued futures would run. With a small frontier,
a rate limit stops new submissions after at most a few in-flight requests.

## Database design

**Why store results as compressed JSON instead of normalised tables?**
Results are written once, read whole, and versioned by `schema_version`.
Queries across scans (history, comparison) need only a few columns, which are
real columns (`repo_url`, `status`, `score`, `commit_sha`). Normalising evidence
rows into tables would help cross-scan analytics that the product does not do.

**How are expired scans removed?**
A sweeper thread runs every ten minutes and at startup: it deletes terminal
scans older than the TTL, keeps at most `NOESIS_MAX_STORED_SCANS`, and trims the
parse cache by `used_at`. Logs go with their scan through `ON DELETE CASCADE`.

## Frontend rendering

**Why canvas for the graph and not SVG?**
The graph redraws on every pan and zoom frame. With SVG every node, label and
edge is a DOM element that the browser styles, lays out and hit-tests. Measured
in headless Chromium with 3,000 modules and 7,474 edges, a canvas frame took
9.7 ms (median); building the same scene in SVG took 185 ms and each transform
plus forced layout 48 ms. Canvas also makes
culling and level-of-detail (no labels below 0.5× zoom) trivial. The cost is
accessibility, which is covered by the keyboard model on the canvas and a
sortable module table as an equivalent view.

**Why not WebGL?**
At the sizes the inspection budget produces, the 2D canvas is fast enough. WebGL
would add shader code and a text-rendering problem for no measured need.

**How does keyboard navigation work on a canvas?**
The canvas is focusable. Arrow keys move the selection to the nearest node in
that direction (preferring the adjacent layer for up and down), Enter opens
dependency impact, `+`, `-` and `0` zoom and fit. The module list provides the
same information as a table with sortable columns.

**Why no frontend framework?**
The UI is a handful of regions that re-render when a small number of state
slices change; most of the heavy drawing is canvas, and long lists are windowed.
A selector-based store and an element helper cover that in about 100 lines, and
the build has two dev dependencies. A framework would be the right call if the
UI grew many interdependent forms.

**How is a stale response prevented from overwriting a newer one?**
Every request that can be superseded (scan polling, impact, search) has an
`AbortController`, and handlers check that the session that issued the request
is still current before writing state.

## Security and operations

**What stops the repository URL from steering requests elsewhere?**
`parse_github_url` accepts only `https://github.com/<owner>/<repo>` with
validated names, and the API base is configuration, not input. Refs are limited
to a character set without `..`.

**Can anything in a scanned repository execute?**
No. Files are read as bytes and parsed with `ast.parse` or the lexer. Nothing is
imported, evaluated or run. The Bob CLI is a configured command run without a
shell and receives only the summary prompt.

**What are the Easter eggs, and are any of them risky?**
The command palette entry `42` shows a short note; The Oracle shows real
timings and recomputes graph invariants from the payload; the jitter seed
`0xC0FFEE` is documented; the About dialog cites Tarjan (1972); a comment in
`digraph.py` reads "Cycles are legal. Infinite traversals are not." None of them
adds a network call, a privilege or an alternative code path.


**Why not deduplicate modules with identical SHAs?**
A content hash identifies bytes, not a module. Relative imports resolve in
context; parse once per SHA/language and resolve independently per path.

**Does missing evidence imply a fixed vulnerability?**
No. Compare coverage first, then occurrence counts. Even a fully inspected
file with no matching evidence is only no longer observed by these rules.
