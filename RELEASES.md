# NOESIS releases

## v0.5.0 — Correctness and release polish

- Coverage-aware evidence comparison with occurrence counts; missing evidence is not automatically resolved.
- Preserve identical-content module identities; share parse/download work by content.
- Handle singleton self-loops and exact memory-budgeted reachability.
- Lexer regression coverage, refined graph and tree, treemap palette, on-demand source context, and fixture launch.
- Preserve Oracle and command 42.
- Local-only live service; isolated fixture-only demo.
- Pinned dependencies, native ESM build, CI workflow and container recipe.
- Five benchmark shapes, fresh fixture screenshots, expanded regression tests.
- Historical exports excluded; original v0.4 archive remains unchanged.

See `VALIDATION.md` for actual checks and unverified deployment steps.

## v0.4.0: Workbench rework

- Backend restructured into a package (`ingestion`, `analysis`, `persistence`,
  `integrations`, `api`) on Starlette; v0.3 endpoints and result fields kept.
- Python parsed with the standard-library AST; JavaScript and TypeScript with a
  token-level lexer; other languages with labelled line patterns.
- Import graph with iterative Tarjan SCC, condensation, layered layout and
  per-module transitive dependent counts.
- Dependency-impact queries, inverted-index search, scan comparison.
- Budgeted file selection (lazy greedy), bounded concurrent downloads, retry and
  rate-limit policy, blob integrity checks, cancellation.
- SQLite sessions with recovery and expiry; parse cache keyed by blob SHA.
- One redaction function applied to evidence, logs, errors, the Bob prompt and
  exports.
- `dependency_risk` reported as not assessed instead of a constant; review
  paths no longer described as runtime paths.
- Next.js frontend replaced by a TypeScript workbench served by the backend:
  three panes, canvas dependency graph, squarified treemap, evidence table,
  impact, outline, comparison, command palette, engine status bar.
- Test suites (pytest, node:test, Playwright) and reproducible benchmarks.
- See `REWORK.md` for the audit that motivated each change.

## v0.3.2 — Workstation polish

- Added sticky report navigation and anchor offsets for long review sessions.
- Increased execution-trace readability and refined workstation spacing.
- Shifted the visual surface toward layered graphite/slate workstation panels rather than repeated near-black cards.
- Preserved v0.3.1 functionality; v0.3.2 is deliberately a presentation/usability release rather than a new finding engine.

## v0.3.1 — Analyst Workstation UI refinement

- Increased report-wide typography and information density.
- Reworked the landing page into a larger operator brief + scan console layout.
- Added proper custom field/button styling for the landing-page input flow.
- Upgraded topology into a larger scrollable canvas with zoom controls, origin reset and a clearer legend.
- Expanded topology labeling, node sizing and inspector readability.
- Enlarged evidence, treemap, remediation and file-risk views.
- Added clearer messaging that NOESIS is a review/triage tool rather than blind exploit automation.

## v0.3.0 — Source Intelligence

- Added bounded source-blob selection and retrieval from GitHub.
- Added direct source evidence for routes, auth guards, validation, database calls, outbound HTTP, config access, dangerous execution/deserialization and credential-like literals.
- Redacted credential-like literals before report serialization.
- Added local import resolution for Python and JS/TS.
- Added typed import topology edges and source-inspected node markers.
- Added source-assisted entry-to-sensitive-sink review paths with auth/validation observations and confidence.

## v0.2.0 — Structural Intelligence Report

- Added repository topology graph: core → components → real files.
- Added typed contains, entry and inferred flow relationships.
- Added exact GitHub byte-size metrics and estimated LOC.
- Added file-mass treemap with risk overlay and inspection.
- Added structural blast-radius heuristic with an explicit evidence disclaimer.

## v0.1.1 — Reliability and interface rework

- Reworked the interface and simplified the loading pipeline.
- Made backend failures visible rather than silently substituting sample output.
- Reduced confidence inflation for unobserved authentication/validation signals.

## v0.1.0 — Initial prototype

- Next.js frontend, FastAPI backend, GitHub ingestion, deterministic structural analysis and JSON report export.
