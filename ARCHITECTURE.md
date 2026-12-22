# Architecture

```
            browser                                   backend (one process)
 ┌────────────────────────────┐        ┌──────────────────────────────────────────────┐
 │ workbench (TypeScript)     │  HTTP  │ api/app.py       Starlette routes, static UI │
 │  state.ts   store, polling ├───────►│ api/scans.py     queue, cancel, sweep        │
 │  views/*    canvas + DOM   │        │ pipeline.py      one scan, end to end        │
 └────────────────────────────┘        │                                              │
                                       │ ingestion/  github.py  ──► GitHub REST API   │
                                       │             selection.py   fixture.py (demo) │
                                       │ analysis/   parsers/  resolve.py  graph/     │
                                       │             indexing/ scoring/   engine.py   │
                                       │ persistence/store.py  ──► SQLite (WAL)       │
                                       │ integrations/bob.py   ──► IBM Bob (optional) │
                                       └──────────────────────────────────────────────┘
```

## Pipeline

One scan runs on a worker thread (`ScanManager`, at most
`NOESIS_MAX_CONCURRENT_SCANS` at once, at most 16 queued).

| Stage | Module | What happens | Failure semantics |
| --- | --- | --- | --- |
| Resolve | `ingestion/github.py` | `GET /repos/{o}/{r}`, then `GET /commits/{ref}` pins the scan to a commit SHA and tree SHA. | 404/422 fail the scan with "not found". 409 "empty repository" produces an empty report. |
| Tree | `github.py` | Recursive tree. `truncated` is kept and shown. Entries beyond `NOESIS_MAX_TREE_ENTRIES` are dropped and reported. | Rate limit beyond the wait budget fails the scan with the reset time. |
| Select | `ingestion/selection.py` | Lazy greedy selection under the file and byte budget (ALGORITHMS.md §5). | Pure function. |
| Cache | `persistence/store.py` | Parse results looked up by `(blob SHA, language, parser version)`. A hit costs no request. | A miss after lookup (evicted) falls back to a download. |
| Fetch + parse | `pipeline.py`, `analysis/parsers` | Blobs downloaded by a bounded pool (`NOESIS_FETCH_CONCURRENCY`, frontier 2× that). Each blob's SHA is verified. Parsing runs on the scan thread. | Per-file failures are recorded and the scan continues. A rate limit stops new downloads; the rest are listed as skipped. Cancellation aborts pending downloads. |
| Report | `analysis/engine.py` | Import resolution, graph algorithms, evidence collection, review paths, scores, legacy v0.3 sections, limitations. | Pure and deterministic given the inputs. |
| Bob (optional) | `integrations/bob.py` | Summary prompt (paths, roles, redacted evidence; never file content) to the CLI or HTTP endpoint; findings merged with `provenance: "bob"`. | Failure is logged and recorded in `limitations`; the local report is still returned. |
| Persist | `store.py` | Result JSON, zlib-compressed, stored with the scan row. | Scans left running by a crash are marked failed at the next start. |

## Evidence model

Every row in the evidence ledger carries:

- `path`, `line`: where it was observed.
- `category`: route, auth, validation, database, external, secret, dangerous, config.
- `method`: `ast`, `lexer` or `pattern`, i.e. how much syntax was understood.
- `confidence`: the rule's own confidence.
- `rule`: a stable rule id such as `py.subprocess-shell`.
- `id`: a fingerprint of path, rule and normalised snippet, independent of the
  line number, used to compare scans.

Three kinds of statement appear in the UI and are kept apart:

1. **Observed**: a construct in an inspected file (evidence rows, routes, imports).
2. **Inferred**: relationships computed from observations (import graph,
   dependents, review paths). Labelled as import relationships, never as
   executed paths.
3. **Unknown**: everything outside the inspected set, listed in `limitations`
   and on every view that depends on it.

## Sanitisation

`analysis/evidence/redact.py` is the single sanitiser. It runs:

- when a parser creates a signal (`SignalSink.add` → `sanitize_snippet`);
- on every log line and error message (`ScanContext.log`, `GitHubError`);
- on the Bob prompt and on every export file.

Parse results are stored only after sanitisation, and raw file content is never
persisted or sent to Bob. The GitHub token lives in process memory and is sent
as a `Bearer` header only to the configured GitHub API host.

## Persistence

SQLite in WAL mode with one connection behind a lock.

| Table | Contents | Retention |
| --- | --- | --- |
| `scans` | status, stage, progress, stats, compressed result | `NOESIS_SCAN_TTL_HOURS` (7 days) and at most `NOESIS_MAX_STORED_SCANS` |
| `scan_logs` | sanitised log lines | deleted with the scan |
| `parse_cache` | parser output by blob SHA, language and parser version | least recently used beyond `NOESIS_PARSE_CACHE_MAX_ROWS` |
| `meta` | schema version | a version change clears cached data |

Cache invalidation is by key: new content means a new blob SHA, a parser or
rule change means a new `PARSER_VERSION`. Import resolution and scoring are not
cached, because they depend on the rest of the tree.

**Multi-user note.** There are no user accounts. A cached parse result is only
read for a blob SHA the requester has just received in a tree fetched with its
own credentials. Because a git blob SHA is a hash of content, a cache hit
cannot reveal content the requester could not already read. Stored scan
results, however, are visible to anyone who can reach the API: run one backend
per trust boundary.

## API

| Method | Path | Purpose |
| --- | --- | --- |
| POST | `/api/analyze` | Start a scan. Body `{"repo_url", "ref"?}`. v0.3-compatible response. |
| GET | `/api/analyze/{id}/progress` | Status, stage, progress, log lines, live stats. |
| GET | `/api/analyze/{id}/result` | 200 with the report; 202 while running; 409 if failed or cancelled. |
| POST | `/api/analyze/{id}/cancel` | Cooperative cancel. |
| GET | `/api/scans?repo_url=&limit=` | Scan history. |
| GET | `/api/scans/{id}/impact?path=&limit=` | Dependency impact for one module. |
| GET | `/api/scans/{id}/search?q=&limit=` | Search with `kind:`, `cat:`, `lang:`, `path:` filters. |
| GET | `/api/scans/compare?base=&head=` | Difference between two completed scans of one repository. |
| GET | `/api/health`, `/api/config` | Liveness; non-secret settings and cache size. |

Responses carry `Cache-Control: no-store` on `/api/*`, and every response carries
a strict Content Security Policy (`default-src 'self'`, no inline script or style).

## Frontend

A framework-free TypeScript application compiled by tsc into native ES modules
with a stylesheet, served by the backend.

- `core/store.ts`: one state object; views subscribe to selected slices and
  re-render only their own region when that slice changes identity.
- `state.ts`: actions and request lifecycle. A `ScanSession` owns the poll
  timer and an `AbortController`; starting or opening another scan aborts the
  previous one. Search and impact requests abort their predecessors.
- Canvas views: the dependency graph (camera, hit testing, minimap) and the
  treemap. DOM views: tree, tables, panels; long lists are windowed.
- `lib/`: pure modules (squarify, tree building, windowing, graph geometry,
  formatting) with unit tests under `frontend/tests`.

Why not Next.js any more: the v0.3 app used Next.js as a static host plus a
proxy for four calls. The workbench is a single client-side page, so the
backend now serves it directly. That removes the proxy hop, its 10-second
timeout and a second configuration file, and the frontend's dependencies drop
to TypeScript and Node type declarations (development only).

## v0.5 trust boundary and source previews

Live mode enforces loopback peer, Host and Origin checks and rejects non-loopback
binding. The public demo uses fixture transport and ephemeral SQLite with live
credentials, external Bob and exports disabled. It is not a multi-user platform.
`GET /api/scans/{id}/source?path=&line=` retrieves the scanned blob SHA on demand
for an inspected file, caps the preview window and applies best-effort redaction.
Source bytes are not persisted. Comparison is coverage-aware and uses evidence
multisets. Parse cache identity is SHA plus language; path identity is independent.
