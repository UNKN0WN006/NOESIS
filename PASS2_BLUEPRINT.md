# NOESIS Pass 2 — Structural Intelligence Blueprint

## Goal
Turn the report from a card-based security dashboard into an inspectable repository system map. Visuals must be generated from repository evidence rather than decorative cyber graphics.

## Evidence model
- **Exact:** GitHub path, byte size, repository tree membership, component classification.
- **Inferred:** component role, entry-point candidacy, source-to-sink paths, risk severity.
- **Heuristic:** estimated LOC and blast radius. These stay labeled as estimates.

## Data contract additions
- `file_metrics[]`: path, exact bytes, estimated LOC, component, risk and issues.
- `topology_nodes[]`: repository core, component nodes and bounded file nodes.
- `topology_edges[]`: `contains`, `entry`, and inferred `flow` relationships.
- `coverage`: tree/index size and graph coverage metadata.

## Frontend composition
1. Report masthead and evidence stamp.
2. Score + dense ledger + risk-vector panel.
3. Large radial system topology with node inspection.
4. File-mass treemap using exact byte weights.
5. Entry/data/boundary findings.
6. Remediation queue and file risk index.

## Visual rules
- Neutral graphite is structural information.
- Red is reserved for actual critical/high security signals.
- No rainbow gradients, decorative floating orbs, fake terminal noise or fake probabilities.
- Large asymmetric instruments instead of repeated identical cards.
- Graph edges always have a named relationship type.

## Next intelligence pass
The graph is currently structural, not an AST/call graph. A later source-content pass can selectively fetch likely entry, auth, database and configuration files, parse imports/routes, and attach evidence snippets without turning the backend into a heavyweight SAST platform.
