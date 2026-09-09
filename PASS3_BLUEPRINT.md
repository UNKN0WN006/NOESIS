# NOESIS v0.3.0 — Source Intelligence Blueprint

v0.3.0 changes the evidence hierarchy. Repository names and paths still help select files, but stronger claims now require inspected source evidence.

## Evidence hierarchy

1. **GitHub tree metadata** — exact path, byte size, blob identity.
2. **Source inspection** — bounded source files selected by entry/sensitivity/component relevance.
3. **Resolved local imports** — Python and JS/TS relative/local imports that map to real repository files.
4. **Source-assisted review paths** — entry files connected through resolved imports to database, external-network, or dangerous-execution sinks.
5. **Heuristics** — blast radius and aggregate risk remain explicitly labeled heuristics.

NOESIS does not claim a full AST, call graph, taint analysis, or exploit proof in v0.3.0.

## Source selection

The GitHub tree is ranked before source is fetched. Entry points, auth/admin files, database/API/external components and sensitive-path files receive priority. Each scan is bounded by:

- `NOESIS_SOURCE_MAX_FILES`
- `NOESIS_SOURCE_MAX_BYTES`
- `NOESIS_SOURCE_FILE_MAX_BYTES`

Without a GitHub token the defaults are intentionally smaller to avoid consuming the unauthenticated API allowance too aggressively.

## Source signals

The deterministic source pass records a bounded ledger of:

- HTTP route declarations
- authentication guards/middleware use
- validation/schema signals
- database operations
- outbound network operations
- config/environment access
- dangerous execution/deserialization primitives
- credential-like string literals

Credential-like literals are redacted before evidence is serialized into the report.

## Network semantics

Topology relations have distinct meanings:

- `contains` — repository/component containment
- `entry` — file identified as an external entry surface
- `import` — local import resolved to an actual repository file
- `flow` — source-assisted review path across resolved local imports

Decorative links are not added.

## Report changes

The report now includes:

- inspected-source coverage (files, bytes and exact lines)
- evidence count and source-fetch failure count
- source-inspected marker on topology nodes
- resolved import links
- source evidence ledger with `file:line`, confidence and redacted snippet
- entry-to-sink review paths showing auth/validation observations
- exact LOC for fetched files; byte-derived LOC remains marked approximate elsewhere

## Deliberate limitations

- Regex/source-pattern inspection is not a parser replacement.
- A guard not observed in an entry file may exist at application/router middleware level.
- A validation signal can exist deeper in a call chain than the inspected entry file.
- Import edges do not prove runtime execution.
- Dependency risk is still a baseline; v0.3.0 does not perform SBOM/CVE resolution.
- Cross-language and dynamic imports are only partially resolvable.

The goal of v0.3.0 is stronger, inspectable evidence without pretending the prototype has semantic guarantees it does not yet have.
