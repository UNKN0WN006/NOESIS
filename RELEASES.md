# NOESIS releases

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
