# REWORK — audit of NOESIS v0.3.2

This is the audit taken before the rework. Each item names the file it came
from and what was done about it. Items marked **verified** were reproduced
against the v0.3.2 code before it was changed.

## Baseline

| Check | Result |
| --- | --- |
| `python -m py_compile backend/*.py` | passes |
| Backend tests | none existed |
| Frontend tests | none existed |
| `npm run build` | could not be run in the rework environment (no registry access, `next` not installed). The rework removed Next.js; see "Frontend" below. |

## Correctness

1. **Credential redaction only covered one evidence category (verified).**
   `source_intelligence._inspect_file` redacted literals only when the line
   matched `SECRET_RE` *and* was recorded as `secret` evidence. The same line
   recorded under another category was stored raw. Input
   `headers = {"Authorization": "Bearer abcdef1234567890"}` produced an `auth`
   evidence row containing the full token. Log messages, error strings, the Bob
   prompt and the JSON export were never sanitised.
   → One sanitiser (`backend/analysis/evidence/redact.py`) now runs at every
   boundary: evidence construction, log append, error capture, export and the
   Bob prompt.

2. **Patterns matched inside strings and comments (verified).**
   `s = "eval(x)"` produced a `dangerous` finding. Single-line comment
   skipping missed block comments, docstrings and trailing comments.
   → Python is parsed with `ast`; JS/TS goes through a lexer that classifies
   strings, template literals, comments and regex literals before rules run.

3. **Path ignore rules used substring matching.**
   `'out/' in path` dropped `src/layout/Header.tsx`; `'build/'` dropped
   `rebuild/`. Component roles had the same defect: `ui` matched `build` and
   `guide`, `db` matched `feedback`, `api` matched `rapid`, `key` matched
   `keyboard`.
   → Rules now match whole path segments and identifier tokens
   (`backend/ingestion/classify.py`).

4. **Non-deterministic ordering.** `_score_files` iterated a `set` and sorted
   by score only, so ties followed hash order. Topology component ordering and
   `file_risks` ties had the same issue. → Every list in the result now has a
   total order with a path tie-break; a test serialises two runs and compares
   bytes.

5. **Import edges presented as runtime paths.** `attack_paths` rationale said
   "sink reachable through resolved local imports", and the topology drew a
   separate `flow` relation duplicating the import chain. An import edge only
   says one module names another. → `flow` edges were removed; review paths
   now say "sink evidence in a module the entry file imports (transitively);
   this does not show the sink executes for this entry".

6. **Fabricated metric.** `dependency_risk` was a constant `30` and carried
   10% of the aggregate weight. → It is now `null` ("not assessed") and is
   excluded from the weighted composite; weights are renormalised.

7. **Misleading labels.** "Exploitability index", a score band named
   "Controlled", "Repository attack-surface map", and `blast_radius` computed
   from an arbitrary formula. → Renamed to *review priority*; `blast_radius` is
   kept as a field for compatibility but is now the measured share of graph
   nodes that transitively import the file.

8. **Duplicate element IDs and a broken anchor.** `dashboard.tsx` rendered
   `id="topology"`, `id="evidence"` and `id="files"` twice each; the jump bar
   linked to `#mass`, which did not exist. → The report page was replaced by
   the workbench; tests assert that element IDs are unique.

9. **Request lifecycle.** The loading page set a `cancelled` flag but never
   aborted in-flight fetches; the backend had no cancel operation, so leaving
   the page left a scan consuming GitHub quota. Failed scans returned HTTP
   202 from `/result`. → `AbortController` on every request, a
   `POST /api/analyze/{id}/cancel` endpoint that sets a cooperative cancel
   flag checked between blob fetches, and `409` for failed or cancelled scans.

10. **Bob mode discarded the local analysis.** With `BOB_MODE=cli|http` the
    report had no file metrics, topology or evidence. The CLI call had no
    timeout. → The local engine always runs; Bob findings are merged with
    `provenance: "bob"`. CLI and HTTP calls have timeouts. A Bob failure is
    logged and the local report is still returned, with the failure recorded in
    `limitations`.

## Performance and reliability

11. Source blobs were fetched sequentially with no retry, no `Retry-After`
    handling and no rate-limit detection. → Bounded thread pool, exponential
    backoff with jitter seeded deterministically, primary/secondary rate-limit
    detection from `X-RateLimit-Remaining`/`Retry-After`.
12. Source selection sorted once and skipped files that overflowed the byte
    budget, without considering redundancy (vendored copies, minified bundles,
    duplicate blobs). → Priority-queue selection with duplicate-blob
    elimination and per-directory diminishing returns.
13. `topology_edges` were built with `next(... for item in self.file_metrics ...)`
    inside a loop — O(E·F). → Dictionary lookups.
14. Every scan re-downloaded and re-scanned every selected blob. → Parse
    results are cached by `(blob sha, language, parser version, rule version)`
    in SQLite. A cached blob is not downloaded.
15. Sessions lived in an unbounded in-process dict: lost on restart, never
    expired. → SQLite store with TTL sweep; scans interrupted by a restart are
    marked `failed` with an explicit reason on startup.

## Security and privacy

16. `bob_service` created `bob-exports/` at import time and wrote every scan
    into the repository working tree. The directory is listed in
    `.gitignore` but 20 files had been committed, including repeated scans
    whose analysis payload was identical apart from session id and timestamp
    (four of `smartpark`, three of `neuro-crypt`, two each of `maaya-jaal` and
    `Diamond_And_Heart`) and an empty `IBM_BOB_DEVELOPMENT_REPORT.md`. A
    development transcript contained local Windows paths. No tokens or
    credentials were found (pattern scan over all files). → Exports are opt-in
    (`NOESIS_EXPORT_DIR`) and sanitised. Historical material moved to
    `docs/ibm-bob-history/`; one export per repeated group is kept and the
    manifest records the session id and timestamp of each removed copy.
17. The GitHub token was sent as `token …`; it is now sent as `Bearer …`, is
    never logged, and is never stored.
18. Raw repository content was not persisted, and still is not. The parse
    cache stores parse results (with sanitised snippets) keyed by blob SHA. A
    cache entry is only read for a SHA the requester has just obtained from a
    tree fetch made with its own credentials, so a hit cannot reveal content
    the requester could not already read.

## Architecture

19. Three modules (`analysis_engine`, `source_intelligence`, `risk_engine`)
    mixed parsing, graph construction, scoring and presentation (topology
    layout weights). Dual `try: from .x / except ImportError: from x` imports
    in every file. → `backend/` is now a package with `ingestion/`,
    `analysis/{parsers,graph,indexing,evidence,scoring}`, `persistence/`,
    `integrations/` and `api/`.
20. FastAPI was used for four routes. The rework runs on Starlette (FastAPI's
    underlying framework) with explicit Pydantic validation. Reasons: fewer
    dependencies, and the rework had to be executed and tested in an
    environment where FastAPI could not be installed. HTTP paths and the JSON
    shape of `AnalysisResult` are unchanged; new fields were added, none were
    removed.
21. `pydantic` v2 deprecation: `json_encoders` in `AnalysisResult`. → Replaced
    by field serializers.

## Frontend

22. The UI was a marketing landing page, a loading page and a long scrolling
    report built from repeated rounded "glass" cards. The topology was a
    radial decoration with a fixed 1600×1080 canvas; the treemap was a flexbox
    with `flex-basis` clamped to 7.5–34%, so areas were not proportional to
    size. `ArchitectureMap.tsx` was unused.
23. Results were stored in `sessionStorage`; large reports could exceed the
    quota and fail silently.
24. Next.js was used as a static host plus a proxy route for four calls. The
    rework replaces it with a TypeScript single-page workbench bundled by
    esbuild and served by the backend: one origin, one process, two dev
    dependencies (`typescript`, `esbuild`). The proxy's 10-second timeout and
    the separate `BACKEND_URL` configuration go away with it.

## Unnecessary abstractions removed

- `BobSession.messages` recorded two hard-coded strings per scan.
- `prompt_templates.py` (24 lines) is folded into the Bob integration.
- `backend/BACKEND_SETUP.md` duplicated the README; its curl examples moved
  into the README's API section.
- `_get_stage_name` mapped progress percentages back to stage names; stages
  are now reported directly by the pipeline.
