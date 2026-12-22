# NOESIS v0.5.0

NOESIS reads a GitHub repository without running it and builds a review
workbench from what it finds. It fetches the tree, parses a budgeted set of
source files (Python with the standard-library AST, JavaScript and TypeScript
with a purpose-built lexer), resolves imports into a module graph, and records
security-relevant evidence with exact file and line.

It is meant for authorised review of code you own or may inspect. It does not
generate exploits and does not execute anything from the repository.

![Dependency graph with core/db.py selected: modules it imports are highlighted in green, modules importing it in amber, and the two import cycles drawn as hatched bands](docs/screenshots/graph.png)

## What it does

- **Module graph.** Import edges from inspected files, laid out in layers (a
  module sits above everything it imports). Import cycles are found with
  Tarjan's algorithm and drawn as groups. Pan, zoom, search, edge-type
  filters, component filter, minimap, and a sortable table as an accessible
  alternative.
- **Dependency impact.** For any module: direct and transitive dependents,
  dependencies, cycle membership, affected components, and how much of the
  answer rests on uninspected files.
- **Evidence ledger.** Routes, authentication and validation constructs,
  database calls (with SQL built from formatted strings marked separately),
  outbound requests, configuration reads, execution and deserialisation sinks,
  and credential-like literals (redacted). Each row records how it was detected
  (`ast`, `lexer`, `pattern`), a rule id and a confidence.
- **Review paths.** Entry files paired with sink evidence in the entry itself or
  in a module it imports. Labelled as import relationships, not executed paths.
- **Treemap.** Squarified; area is proportional to file size in bytes. Colour
  can show language, review priority or evidence density.
- **Search.** Inverted index over paths, symbols, routes and evidence, with
  prefix matching and `kind:`, `cat:`, `lang:`, `path:` filters.
- **Incremental scans and comparison.** Parse results are cached by git blob
  SHA, so an unchanged file is not downloaded again. Two scans of the same
  repository (for example two branches or tags) can be compared: files added,
  removed and modified, coverage-aware evidence changes, import edges and cycles.
- **Honest scope.** Every view lists what it cannot see: uninspected files,
  truncated trees, parser fallbacks, unresolved imports.

| Treemap | Evidence |
| --- | --- |
| ![Treemap coloured by evidence rows per inspected file](docs/screenshots/treemap.png) | ![Evidence table filtered to all categories](docs/screenshots/evidence.png) |
| **Dependency impact** | **Scan comparison** |
| ![Impact view for core/db.py](docs/screenshots/impact.png) | ![Comparison of the v1 tag against main](docs/screenshots/compare.png) |

The screenshots show demo mode, which scans a fixture repository bundled with
the backend.

## Quick start

Requirements: Python 3.11 or later, Node.js 22 recommended (only to build the UI).

```bash
python -m venv .venv
source .venv/bin/activate            # Windows: .venv\Scripts\activate
pip install -r backend/requirements-lock.txt

cd frontend
npm ci
npm run build                        # writes frontend/dist
cd ..

cp backend/.env.example backend/.env # optional; set GITHUB_TOKEN here
python -m backend.main
```

Open `http://127.0.0.1:8000`. The backend serves the UI and the API from one
origin.

To try it without GitHub access:

```bash
NOESIS_DEMO_MODE=true python -m backend.main
```

Demo mode scans `backend/demo/repos/noesis-demo/inventory-service`, a small
Python and TypeScript service with refs `main` and `v1`. The UI shows a
permanent "Demo mode" marker.

For frontend work, `npm run watch` in `frontend/` rebuilds on change; reload
the page served by the backend. Restart the watcher after CSS or asset changes.
The release includes a pinned npm lockfile; use `npm ci`. The downloadable ZIP
also includes the built frontend.

## Configuration

All settings are environment variables (see `backend/.env.example`). Invalid
values stop the backend at startup with every problem listed.

| Variable | Default | Meaning |
| --- | --- | --- |
| `GITHUB_TOKEN` | unset | Raises the API limit from 60 to 5,000 requests per hour and allows private repositories the token can read. |
| `NOESIS_SOURCE_MAX_FILES` | 14 / 60 | Files inspected per scan, without / with a token. |
| `NOESIS_SOURCE_MAX_BYTES` | 420 KB / 1.5 MB | Bytes inspected per scan. |
| `NOESIS_SOURCE_FILE_MAX_BYTES` | 120 KB / 200 KB | Larger files are not downloaded. |
| `NOESIS_FETCH_CONCURRENCY` | 4 | Parallel blob downloads per scan. |
| `NOESIS_MAX_CONCURRENT_SCANS` | 2 | Scans running at once; up to 16 more may queue. |
| `NOESIS_DATA_DIR` | `var` | SQLite database and exports. |
| `NOESIS_SCAN_TTL_HOURS` | 168 | Completed scans older than this are deleted. |
| `NOESIS_DEMO_MODE` | false | Scan the bundled fixture instead of GitHub. |
| `BOB_MODE` | local | `local`, `cli` or `http` (IBM Bob; see below). |
| `NOESIS_EXPORT_DIR` | unset | Write a sanitised JSON export of every scan here. |

## IBM Bob

`BOB_MODE=cli` runs `BOB_CLI_COMMAND` (without a shell) with the prompt on
stdin; `BOB_MODE=http` POSTs `{"prompt": ...}` to `BOB_API_ENDPOINT` with
`BOB_API_KEY` as a bearer token. The local engine always runs first; Bob's
architecture, entry-point, finding and suggestion items are merged with
`provenance: "bob"` and labelled in the UI. The prompt contains paths, roles,
redacted evidence and review paths, never file content. If Bob fails, the scan
still completes with the local findings and the failure is listed under
limitations. In a Bob mode, exports go to `$NOESIS_DATA_DIR/exports` unless
`NOESIS_EXPORT_DIR` is set. Historical integration exports are excluded from this release; see
`docs/ibm-bob-history/README.md`.

## API

```bash
# Start a scan (ref is optional: branch, tag or commit SHA)
curl -s -X POST localhost:8000/api/analyze \
  -H 'Content-Type: application/json' \
  -d '{"repo_url": "https://github.com/owner/repo", "ref": "main"}'

curl -s localhost:8000/api/analyze/$ID/progress     # status, stage, logs, stats
curl -s localhost:8000/api/analyze/$ID/result       # 202 running, 409 failed or cancelled
curl -s -X POST localhost:8000/api/analyze/$ID/cancel
curl -s 'localhost:8000/api/scans?repo_url=https://github.com/owner/repo'
curl -s "localhost:8000/api/scans/$ID/impact?path=src/db.py"
curl -s "localhost:8000/api/scans/$ID/search?q=kind:symbol%20auth"
curl -s "localhost:8000/api/scans/compare?base=$OLD&head=$NEW"
curl -s "localhost:8000/api/scans/$ID/source?path=src/db.py"
curl -s localhost:8000/api/health
```

The four v0.3 endpoints keep their paths and the v0.3 fields of the result,
including their JSON names (`desc`, `auth`, `from`, `to`, `validation`, `why`,
`fix`, `files`, `code_snippet`). Two changes: a failed scan's `/result` now
returns 409 instead of 202, and `score_breakdown.dependency_risk` is `null`
because it is not assessed. Full reference: `ARCHITECTURE.md`.

## Supported languages

| Language | Parsing | Import graph | Evidence |
| --- | --- | --- | --- |
| Python | standard-library `ast` | relative, absolute, suffix-matched | full rule set |
| JavaScript, TypeScript, JSX, TSX | token-level lexer | relative, `index.*`, `.js → .ts`, tsconfig `paths`/`baseUrl` | full rule set |
| Go, Java, Kotlin, Rust, PHP, Ruby, C, C++, C#, Swift, Scala, SQL, Shell | line patterns on comment- and string-blanked text | imports recorded, not resolved | reduced rule set, lower confidence |

## Algorithms

| Problem | Approach | Cost |
| --- | --- | --- |
| Import cycles | Iterative Tarjan SCC | O(V + E), plus deterministic member sorting |
| Ordering despite cycles | Condensation + Kahn with a min-heap | O(V + E + C log C + E_c log E_c) |
| Readable layout | Longest-path layers + barycentre sweeps | O(C + E_c) + O(sweeps · (C log C + E_c)) |
| Dependents of every module | Batched exact bitset DP; traversal fallback | See ALGORITHMS.md §4 |
| Impact of one module | BFS on the reverse adjacency, memoised per scan | O(V + E) |
| What to download | Lazy greedy over a max-heap with per-directory decay | O((n + r) log n) heap operations |
| Search | Inverted index, sorted vocabulary, binary-search prefix ranges | O(log T + matches) |
| File treemap | Squarified layout (Bruls et al.) | O(n log n) |

Details, invariants and worked examples: `ALGORITHMS.md`.

## Benchmarks

The v0.5 shape suite tests sparse DAGs, chains, disconnected graphs, one large
SCC and many small SCCs at 1,000 and 10,000 modules. Exact results agree across
32 MiB and 4 MiB estimated closure budgets. On the 10,000-module chain the
measured Python allocation peak fell from 13.731 MiB to 2.065 MiB, with median
reachability time increasing from 11.395 ms to 23.861 ms. This is not an RSS
limit. See `BENCHMARKS.md` for methodology, all measurements and historical v0.4
results.

## Security and privacy model

- Nothing from a scanned repository is executed, imported or evaluated.
- Repository URLs must be `https://github.com/<owner>/<repo>`; refs are
  restricted to a safe character set.
- One redaction function runs on evidence snippets, log lines, error messages,
  the Bob prompt and exports. Provider token formats, credential assignments,
  `Authorization` header values, URL credentials and secret query parameters
  are masked.
- Raw file content is not persisted. The parse cache holds parser output (with
  redacted snippets) keyed by blob SHA; a cache entry is only read for a SHA
  the requester just obtained with its own credentials.
- The GitHub token is kept in memory, sent only to the configured API host as
  a bearer token, and never logged or returned by `/api/config`.
- Live mode is single-user and loopback-only, with peer, Host and Origin checks.
  Do not put it behind a public proxy. Public demo mode uses only bundled fixtures,
  an in-memory store, and disables live GitHub credentials, exports and Bob.
  It is not a multi-tenant private-repository service.
- Source previews fetch the scanned SHA on demand for inspected files only.
  Preview redaction is best effort, not a proof that source contains no secrets.
- Responses carry a strict Content Security Policy and `no-store` on the API.

## Known limitations

- Only inspected files contribute import edges and evidence. Large
  repositories without a token are mostly metadata-only.
- Absence of an authentication or validation construct is not proof of its
  absence: middleware, decorators applied elsewhere and framework defaults are
  not traced.
- No data-flow or taint analysis. Review paths are import reachability.
- Package (dependency) vulnerabilities are not assessed.
- Dynamic imports with computed specifiers, monorepo workspace packages and
  tsconfig `extends` are not resolved.
- GitHub truncates recursive trees above roughly 100,000 entries or 7 MB;
  truncated scans say so.
- Exact reachability can be expensive on huge graphs. Closure batches target
  an estimated 32 MiB allocation budget; other graph and interpreter allocations
  are additional. Very small budgets trigger an exact traversal fallback.
- The JS/TS lexer is not a complete language parser or semantic analyser.

## Development

```bash
pip install -r backend/requirements-dev.txt
cd frontend && npm ci && npm test && npm run typecheck && npm run build && cd ..
python -m pytest                       # backend unit, integration and API tests, plus browser
                                       # tests when Playwright, Chromium and frontend/dist exist
python -m benchmarks.run_backend
python -m benchmarks.run_frontend
```

Layout:

```
backend/
  api/            HTTP routes, scan queue
  analysis/       parsers/, graph/, indexing/, evidence/, scoring/, engine.py, resolve.py, compare.py
  ingestion/      GitHub client, transport, selection, path classification, demo fixture transport
  integrations/   IBM Bob
  persistence/    SQLite store
  demo/repos/     fixture repository for demo mode and tests
  tests/          pytest suite; tests/e2e for the browser
frontend/
  src/            core/ (store, DOM helper), api/, lib/ (pure, tested), views/
  styles/         one stylesheet
  tests/          node:test unit tests
benchmarks/       reproducible benchmark scripts and their results
docs/             screenshots, IBM Bob history, superseded v0.3 documents
```

Contributions: open an issue describing the change first. Keep algorithms
deterministic, add a test that fails without the change, and update
`ALGORITHMS.md` or `ARCHITECTURE.md` when behaviour changes. Run the commands
above before submitting.

Further reading: `ARCHITECTURE.md` (pipeline, data model, API),
`ALGORITHMS.md`, `BENCHMARKS.md`, `REWORK.md` (audit of v0.3 and what changed),
`INTERVIEW_NOTES.md`.

## Licences and attribution

- NOESIS: MIT, see `LICENSE`.
- Fira Sans (Mozilla / Carrois Apostrophe) and IBM Plex Mono (IBM): SIL Open
  Font License 1.1; licence texts in `frontend/public/fonts/`. The bundled
  files are Latin subsets.
- Squarified treemaps: M. Bruls, K. Huizing, J. J. van Wijk, *Squarified
  Treemaps*, Data Visualization 2000.
- Strongly connected components: R. E. Tarjan, *Depth-first search and linear
  graph algorithms*, SIAM Journal on Computing 1(2), 1972.

## v0.5 release and demo

See `RELEASES.md` and `VALIDATION.md` for the verified checks and outstanding
limitations. An isolated demo container is described in `compose.demo.yml`
(`docker compose -f compose.demo.yml up --build`). Docker and network-based
validation must be rerun on a host with the relevant tools and connectivity.

![Source context with masked literal and line numbers](docs/screenshots/source.png)
