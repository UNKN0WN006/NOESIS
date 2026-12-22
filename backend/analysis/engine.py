"""Turn a repository snapshot plus parse results into an AnalysisResult.

Pipeline (all deterministic, no I/O):
  files -> resolve imports -> module graph -> SCC / layers / dependents
        -> review paths -> scores -> report sections
"""

from __future__ import annotations

import hashlib
import posixpath
import re
import time
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any

from ..ingestion.classify import is_entry_candidate, is_ignored, is_source, language_of, role_of
from ..models import (
    AnalysisResult, ArchitectureComponent, AttackPath, CoverageSummary, DataFlow, EntryPoint, FileMetric,
    FileRisk, GraphEdge, GraphNode, GraphPayload, ModuleImport, ModuleOutline, ModuleRoute, ModuleSymbol,
    PrivilegeIssue, RefactorSuggestion, RepoFile, ScoreBreakdown, SourceEvidence, TopologyEdge, TopologyNode,
)
from .graph.digraph import (
    DiGraph, condense, longest_path_layers, order_within_layers, strongly_connected_components,
    transitive_dependent_counts, reachability_batch_width,
)
from .parsers.base import ParseResult
from .resolve import AliasConfig, Resolver, alias_config
from .scoring import risk

MAX_EVIDENCE = 2_000
MAX_REVIEW_PATHS = 40
REVIEW_PATH_DEPTH = 4
SINK_PRIORITY = ('dangerous', 'database', 'external')
COMPONENT_DESCRIPTIONS = {
    'auth': 'Authentication and authorisation',
    'admin': 'Administrative interfaces',
    'api': 'Routes, handlers and controllers',
    'database': 'Data access and persistence',
    'external': 'External integrations and clients',
    'ui': 'User interface',
    'config': 'Configuration',
    'tests': 'Tests and fixtures',
    'core': 'Other application code',
}


@dataclass
class InspectedFile:
    path: str
    sha: str
    size: int
    language: str
    parse: ParseResult
    cached: bool = False
    parse_ms: float = 0.0


@dataclass
class ScanSnapshot:
    owner: str
    repo: str
    repo_url: str
    tree: list[dict]
    inspected: list[InspectedFile]
    ref: str | None = None
    commit_sha: str | None = None
    default_branch: str | None = None
    tree_truncated: bool = False
    tree_capped: int = 0
    resolution_configs: dict[str, str] = field(default_factory=dict)
    fetch_failures: list[tuple[str, str]] = field(default_factory=list)
    empty_repository: bool = False


def evidence_id(path: str, category: str, rule: str, snippet: str) -> str:
    """Fingerprint independent of line number, so moved code keeps its id."""
    normalised = re.sub(r'\s+', ' ', snippet).strip().lower()
    return hashlib.sha1(f'{path}\0{category}\0{rule}\0{normalised}'.encode()).hexdigest()[:16]


def next_route_path(path: str) -> str | None:
    """Route path implied by Next.js file conventions, if any."""
    parts = path.split('/')
    if 'pages' in parts and 'api' in parts[parts.index('pages') + 1:parts.index('pages') + 2]:
        start = parts.index('pages') + 1
        stem = posixpath.splitext('/'.join(parts[start:]))[0]
        return '/' + re.sub(r'/index$', '', stem)
    if parts[-1].split('.')[0] == 'route' and 'app' in parts:
        start = parts.index('app') + 1
        segments = [s for s in parts[start:-1] if not (s.startswith('(') and s.endswith(')'))]
        return '/' + '/'.join(segments)
    return None


class ReportBuilder:
    def __init__(self, snapshot: ScanSnapshot, session_id: str, demo: bool = False):
        self.s = snapshot
        self.session_id = session_id
        self.demo = demo
        self.timings: dict[str, float] = {}
        self.blobs = sorted(
            (e for e in snapshot.tree if e.get('type', 'blob') == 'blob' and not is_ignored(e.get('path', ''))),
            key=lambda e: e['path'],
        )
        self.inspected = {item.path: item for item in snapshot.inspected}
        self.roles = {e['path']: role_of(e['path']) for e in self.blobs}

    def _time(self, label: str, started: float) -> None:
        self.timings[label] = round((time.perf_counter() - started) * 1000, 2)

    # Imports and graph --------------------------------------------------------

    def resolve_imports(self) -> None:
        started = time.perf_counter()
        configs: list[AliasConfig] = []
        for path, text in sorted(self.s.resolution_configs.items()):
            config = alias_config(path, text)
            if config:
                configs.append(config)
        resolver = Resolver((e['path'] for e in self.blobs), configs)
        self.modules: list[ModuleOutline] = []
        edges: dict[tuple[str, str], dict[str, Any]] = {}
        self.external_imports: dict[str, list[str]] = {}
        for path in sorted(self.inspected):
            item = self.inspected[path]
            imports: list[ModuleImport] = []
            externals: set[str] = set()
            for ref in item.parse.imports:
                for resolution in resolver.resolve(path, item.language, ref):
                    imports.append(ModuleImport(
                        specifier=ref.specifier, line=ref.line, kind=ref.kind, target=resolution.target,
                        external=resolution.external, resolution=resolution.resolution,
                    ))
                    if resolution.target:
                        key = (path, resolution.target)
                        edge = edges.setdefault(key, {'kinds': set(), 'resolution': resolution.resolution, 'line': ref.line})
                        edge['kinds'].add(ref.kind)
                        edge['line'] = min(edge['line'], ref.line)
                    elif resolution.resolution == 'external' and resolution.external:
                        externals.add(resolution.external)
            self.external_imports[path] = sorted(externals)
            routes = [ModuleRoute(method=r.method, path=r.path or next_route_path(path), line=r.line, handler=r.handler) for r in item.parse.routes]
            implied = next_route_path(path)
            if implied and not routes and '/pages/api/' in f'/{path}':
                routes.append(ModuleRoute(method='ANY', path=implied, line=1, handler='default'))
            self.modules.append(ModuleOutline(
                path=path, language=item.language, parser=item.parse.parser, parse_ok=item.parse.ok,
                parse_error=item.parse.error, lines=item.parse.line_count, cached=item.cached,
                imports=imports,
                symbols=[ModuleSymbol(name=s.name, kind=s.kind, line=s.line, end_line=s.end_line, exported=s.exported) for s in item.parse.symbols],
                routes=routes, signals_dropped=item.parse.signals_dropped,
            ))
        self.module_by_path = {m.path: m for m in self.modules}
        self.edges = edges
        self._time('resolve_imports', started)

    def build_graph(self) -> None:
        started = time.perf_counter()
        node_names = set(self.inspected)
        self.graph = DiGraph(node_names, self.edges.keys())
        components = strongly_connected_components(self.graph)
        self.condensation = condense(self.graph, components)
        component_layer = longest_path_layers(self.condensation)
        component_order = order_within_layers(self.condensation, component_layer)
        self.dependents = transitive_dependent_counts(self.graph, self.condensation)
        self.cycle_groups: list[list[str]] = []
        cyclic_index: dict[int, int] = {}
        cyclic_components = set(self.condensation.cyclic_components)
        for component, members in enumerate(self.condensation.members):
            if component in cyclic_components:
                cyclic_index[component] = len(self.cycle_groups)
                self.cycle_groups.append([self.graph.names[m] for m in members])

        # Members of one SCC share a layer; spread them inside it by name.
        layer_slots: dict[int, list[tuple[int, int, str]]] = defaultdict(list)
        for node, name in enumerate(self.graph.names):
            component = self.condensation.component_of[node]
            layer_slots[component_layer[component]].append((component_order[component], node, name))
        self.node_layout: dict[str, tuple[int, int]] = {}
        for level, slots in layer_slots.items():
            for position, (_, _, name) in enumerate(sorted(slots)):
                self.node_layout[name] = (level, position)
        self.node_scc = {
            name: cyclic_index.get(self.condensation.component_of[node], -1)
            for node, name in enumerate(self.graph.names)
        }
        self.layer_count = (max(component_layer) + 1) if component_layer else 0
        self._time('graph', started)

    # Evidence and review paths -------------------------------------------------

    def collect_evidence(self) -> None:
        started = time.perf_counter()
        rows: list[SourceEvidence] = []
        for path in sorted(self.inspected):
            for signal in self.inspected[path].parse.signals:
                rows.append(SourceEvidence(
                    id=evidence_id(path, signal.category, signal.rule, signal.snippet),
                    path=path, line=signal.line, category=signal.category, title=signal.title,
                    evidence=signal.snippet, severity=signal.severity, confidence=signal.confidence,
                    method=signal.method, rule=signal.rule,
                ))
        rows.sort(key=lambda r: (r.path, r.line, r.category, r.rule))
        self.evidence_truncated = max(0, len(rows) - MAX_EVIDENCE)
        if self.evidence_truncated:
            # Keep the most severe rows when the cap applies.
            rank = {'critical': 0, 'high': 1, 'medium': 2, 'low': 3}
            keep = sorted(rows, key=lambda r: (rank[r.severity.value], r.path, r.line))[:MAX_EVIDENCE]
            rows = sorted(keep, key=lambda r: (r.path, r.line, r.category, r.rule))
        self.evidence = rows
        self.signals_by_path: dict[str, list[SourceEvidence]] = defaultdict(list)
        for row in rows:
            self.signals_by_path[row.path].append(row)
        self._time('evidence', started)

    def _categories(self, path: str) -> set[str]:
        return {row.category for row in self.signals_by_path.get(path, [])}

    def _entry_files(self) -> list[str]:
        entries = []
        for path in sorted(self.inspected):
            module = self.module_by_path[path]
            if module.routes or is_entry_candidate(path):
                entries.append(path)
        return entries

    def review_paths(self) -> None:
        started = time.perf_counter()
        index = self.graph.index
        names = self.graph.names
        paths: list[AttackPath] = []
        for entry in self._entry_files():
            module = self.module_by_path[entry]
            categories = self._categories(entry)
            auth = 'auth' in categories
            validation = 'validation' in categories
            chain, sink_type = self._nearest_sink(index[entry], names)
            sink = chain[-1] if sink_type else None
            sql_formatting = bool(sink) and any(
                row.category == 'database' and row.severity.value == 'high' for row in self.signals_by_path.get(sink, [])
            )
            secret = any('secret' in self._categories(step) for step in chain)
            hops = len(chain) - 1 if sink_type else 0
            score = risk.path_score(auth, validation, sink_type, sql_formatting, secret, hops)
            sink_line = None
            if sink_type:
                sink_line = next((r.line for r in self.signals_by_path.get(sink, []) if r.category == sink_type), None)
            first_route = module.routes[0] if module.routes else None
            rationale = [
                'route declaration in entry file' if module.routes else 'entry file by path convention',
                'authentication construct observed in entry file' if auth else 'no authentication construct observed in entry file',
                'validation construct observed in entry file' if validation else 'no validation construct observed in entry file',
            ]
            if sink_type and hops:
                rationale.append(
                    f'{sink_type} sink evidence in {sink}, which the entry file imports through {hops} hop(s); '
                    'an import does not show that this entry executes the sink'
                )
            elif sink_type:
                rationale.append(f'{sink_type} sink evidence in the entry file itself')
            else:
                rationale.append(f'no sink evidence within {REVIEW_PATH_DEPTH} import hops')
            confidence = 'high' if (module.routes and hops <= 1 and sink_type) else 'medium' if hops <= 2 else 'low'
            paths.append(AttackPath(
                entry_file=entry, route=first_route.path if first_route else None,
                method=first_route.method if first_route else None, steps=chain if sink_type else [entry],
                sink=sink, sink_type=sink_type, sink_line=sink_line, auth_observed=auth,
                validation_observed=validation, risk_score=score, severity=risk.severity_for(score),
                confidence=confidence, rationale='; '.join(rationale) + '.',
                basis='same-file' if sink_type and not hops else 'import-reachability',
            ))
        paths.sort(key=lambda p: (-p.risk_score, p.entry_file))
        self.paths = paths[:MAX_REVIEW_PATHS]
        self._time('review_paths', started)

    def _nearest_sink(self, start: int, names: list[str]) -> tuple[list[str], str | None]:
        """Level-order search; at each depth prefer dangerous > database > external,
        then the smallest path. Parent links give the chain."""
        parent = {start: start}
        frontier = [start]
        for depth in range(REVIEW_PATH_DEPTH + 1):
            best: tuple[int, str, int] | None = None
            for node in frontier:
                categories = self._categories(names[node])
                for rank, sink in enumerate(SINK_PRIORITY):
                    if sink in categories:
                        candidate = (rank, names[node], node)
                        if best is None or candidate < best:
                            best = candidate
                        break
            if best is not None:
                chain = [best[2]]
                while chain[-1] != start:
                    chain.append(parent[chain[-1]])
                return [names[n] for n in reversed(chain)], SINK_PRIORITY[best[0]]
            next_frontier: list[int] = []
            for node in frontier:
                for neighbour in self.graph.forward[node]:
                    if neighbour not in parent:
                        parent[neighbour] = node
                        next_frontier.append(neighbour)
            frontier = sorted(next_frontier)
            if not frontier:
                break
        return [names[start]], None

    # Scores and report sections -------------------------------------------------

    def score_files(self) -> None:
        path_scores = {p.entry_file: p.risk_score for p in self.paths}
        entries = set(self._entry_files())
        self.file_scores: dict[str, tuple[int, list[str]]] = {}
        for entry in self.blobs:
            path = entry['path']
            if not is_source(path):
                continue
            signals = [(row.category, row.severity.value) for row in self.signals_by_path.get(path, [])]
            self.file_scores[path] = risk.file_score(
                self.roles[path], path in entries or is_entry_candidate(path), signals, path_scores.get(path)
            )

    def breakdown(self) -> ScoreBreakdown:
        entries = []
        privileged = []
        for path in self._entry_files():
            row = {'path': path, 'auth_observed': 'auth' in self._categories(path)}
            entries.append(row)
            if self.roles.get(path) in ('admin', 'auth'):
                privileged.append(row)
        sink_paths = [{'validation_observed': p.validation_observed} for p in self.paths if p.sink_type]
        counts = Counter(row.category for row in self.evidence)
        secret_files = len({row.path for row in self.evidence if row.category == 'secret'})
        return ScoreBreakdown(**risk.score_breakdown(entries, privileged, sink_paths, counts, secret_files))

    def architecture(self) -> list[ArchitectureComponent]:
        by_role: dict[str, list[str]] = defaultdict(list)
        for entry in self.blobs:
            if is_source(entry['path']):
                by_role[self.roles[entry['path']]].append(entry['path'])
        depends: dict[str, set[str]] = defaultdict(set)
        for source, target in self.edges:
            a, b = self.roles.get(source, 'core'), self.roles.get(target, 'core')
            if a != b:
                depends[a].add(b)
        out = []
        for role in sorted(by_role):
            files = by_role[role]
            top = max((self.file_scores.get(f, (0, []))[0] for f in files), default=0)
            out.append(ArchitectureComponent(
                name=role, files=files[:16], description=COMPONENT_DESCRIPTIONS.get(role, role),
                risk_level=risk.severity_for(top), external_interface=role in ('api', 'admin', 'external'),
                depends_on=sorted(depends.get(role, ())), file_count=len(files),
            ))
        return out

    def entry_points(self) -> list[EntryPoint]:
        out = []
        for path in self._entry_files():
            module = self.module_by_path[path]
            auth_rows = [r for r in self.signals_by_path.get(path, []) if r.category == 'auth']
            method = None
            if auth_rows:
                text = ' '.join(f'{r.title} {r.evidence}'.lower() for r in auth_rows)
                method = 'token' if any(w in text for w in ('jwt', 'bearer', 'token')) else 'session' if 'session' in text else 'guard'
            score = self.file_scores.get(path, (0, []))[0]
            out.append(EntryPoint(
                path=path, handler=posixpath.splitext(posixpath.basename(path))[0], auth_method=method,
                risk_level=risk.severity_for(score), input_types=['http'] if module.routes else [],
                routes=[f'{r.method} {r.path or ""}'.strip() for r in module.routes[:20]],
            ))
        return out

    def data_flows(self) -> list[DataFlow]:
        return [
            DataFlow(source=p.entry_file, sink=p.sink, validation_present=p.validation_observed,
                     risk_level=p.severity, intermediate_steps=p.steps[1:-1], basis=p.basis)
            for p in self.paths if p.sink
        ]

    def findings(self) -> tuple[list[PrivilegeIssue], list[RefactorSuggestion]]:
        issues: list[PrivilegeIssue] = []
        suggestions: list[RefactorSuggestion] = []
        no_auth = sorted(p.entry_file for p in self.paths if not p.auth_observed and self.module_by_path[p.entry_file].routes)
        dangerous = sorted({r.path for r in self.evidence if r.category == 'dangerous'})
        secrets = sorted({r.path for r in self.evidence if r.category == 'secret'})
        sql = sorted({r.path for r in self.evidence if r.category == 'database' and r.severity.value == 'high'})
        unvalidated = sorted(p.entry_file for p in self.paths if p.sink and not p.validation_observed)

        if secrets:
            issues.append(PrivilegeIssue(
                component='configuration', issue=f'Credential-like literals in {len(secrets)} inspected files',
                severity='critical', affected_entry_points=secrets[:12], remediation_effort='medium',
                rationale='Values are redacted in this report. Confirm whether each is a real credential; if so, rotate it and load it from the environment or a secret store.',
            ))
            suggestions.append(RefactorSuggestion(
                reason='Credential-like literals in source', impacted_files=secrets, severity='critical', effort='medium',
                recommendation='Rotate any real credential and read it from configuration at runtime.',
                code_example='signing_key = os.environ["SIGNING_KEY"]',
            ))
        if dangerous:
            issues.append(PrivilegeIssue(
                component='execution-sinks', issue=f'Execution, deserialisation or raw-HTML sinks in {len(dangerous)} files',
                severity='high', affected_entry_points=dangerous[:12], remediation_effort='medium',
                rationale='These calls are high impact if request data reaches them. Trace each argument to its origin.',
            ))
            suggestions.append(RefactorSuggestion(
                reason='Execution or deserialisation sinks in source', impacted_files=dangerous, severity='high', effort='medium',
                recommendation='Pass argument vectors instead of shell strings, use safe loaders, and avoid evaluating strings.',
                code_example='subprocess.run(["tar", "-czf", archive, directory], check=True)',
            ))
        if sql:
            suggestions.append(RefactorSuggestion(
                reason='SQL text built from formatted strings', impacted_files=sql, severity='high', effort='low',
                recommendation='Use bound parameters; never interpolate request data into SQL text.',
                code_example='cursor.execute("SELECT * FROM items WHERE id = ?", (item_id,))',
            ))
        if no_auth:
            issues.append(PrivilegeIssue(
                component='entry-points', issue=f'No authentication construct observed in {len(no_auth)} route files',
                severity='medium', affected_entry_points=no_auth[:12], remediation_effort='low',
                rationale='Authentication is often applied by middleware or a router outside the inspected file. Confirm before treating these as unprotected.',
            ))
            suggestions.append(RefactorSuggestion(
                reason='Route files without an observed authentication construct', impacted_files=no_auth, severity='medium', effort='low',
                recommendation='Check router- or app-level middleware first. Where a route is meant to be protected and is not, add the shared guard at the router.',
            ))
        if unvalidated:
            issues.append(PrivilegeIssue(
                component='input-handling', issue=f'{len(unvalidated)} review paths reach a sink with no validation construct in the entry file',
                severity='high' if sql or dangerous else 'medium', affected_entry_points=unvalidated[:12], remediation_effort='medium',
                rationale='Validation may happen deeper in the call chain. The path is an import relationship, not a traced data flow.',
            ))
            suggestions.append(RefactorSuggestion(
                reason='Sinks reachable by import from entry files without observed validation', impacted_files=unvalidated,
                severity='medium', effort='medium',
                recommendation='Validate request bodies against a schema at the boundary and keep parameterisation at the sink.',
                code_example='payload = ItemCreate.model_validate(body)',
            ))
        return issues, suggestions

    def build(self, diagnostics: dict[str, Any] | None = None) -> AnalysisResult:
        self.resolve_imports()
        self.build_graph()
        self.collect_evidence()
        self.review_paths()
        started = time.perf_counter()
        self.score_files()
        breakdown = self.breakdown()
        score = risk.aggregate(breakdown.model_dump())
        evidence_per_file = Counter(row.path for row in self.evidence)

        files = []
        source_bytes = 0
        for entry in self.blobs:
            path = entry['path']
            size = int(entry.get('size') or 0)
            source = is_source(path)
            if source:
                source_bytes += size
            files.append(RepoFile(
                path=path, size=size, sha=entry.get('sha'), language=language_of(path), role=self.roles[path], source=source,
                inspected=path in self.inspected, evidence=evidence_per_file.get(path, 0),
                risk=self.file_scores.get(path, (0, []))[0],
            ))

        ranked = sorted(self.file_scores.items(), key=lambda item: (-item[1][0], item[0]))
        file_risks = [
            FileRisk(path=path, risk_score=s, issues=issues[:5], severity=risk.severity_for(s), language=language_of(path))
            for path, (s, issues) in ranked[:40]
        ]
        sizes = {e['path']: int(e.get('size') or 0) for e in self.blobs}
        resolved_counts = Counter(source for source, _ in self.edges)
        file_metrics = [
            FileMetric(
                path=path, size_bytes=sizes[path], estimated_loc=max(1, round(sizes[path] / 38)) if sizes[path] else 0,
                exact_loc=self.inspected[path].parse.line_count if path in self.inspected else None,
                source_analyzed=path in self.inspected, import_count=resolved_counts.get(path, 0),
                evidence_count=evidence_per_file.get(path, 0), language=language_of(path), component=self.roles[path],
                risk_score=s, severity=risk.severity_for(s), issues=issues[:5],
            )
            for path, (s, issues) in ranked[:160]
        ]

        names = self.graph.names
        graph_total = max(1, len(names) - 1)
        nodes = []
        for node, name in enumerate(names):
            level, order = self.node_layout[name]
            nodes.append(GraphNode(
                id=name, language=language_of(name), role=self.roles.get(name, 'core'), inspected=name in self.inspected,
                scc=self.node_scc[name], layer=level, order=order, in_degree=len(self.graph.reverse[node]),
                out_degree=len(self.graph.forward[node]), dependents=self.dependents[node],
                evidence=evidence_per_file.get(name, 0), risk=self.file_scores.get(name, (0, []))[0],
            ))
        edges = [
            GraphEdge(source=s, target=t, kinds=sorted(meta['kinds']), resolution=meta['resolution'], line=meta['line'])
            for (s, t), meta in sorted(self.edges.items())
        ]
        graph = GraphPayload(nodes=nodes, edges=edges, cycles=self.cycle_groups, layers=self.layer_count, is_dag=not self.cycle_groups)
        topology_nodes, topology_edges = self.topology(file_metrics, graph_total)

        inspected_bytes = sum(item.size for item in self.inspected.values())
        parse_failures = sum(1 for item in self.inspected.values() if not item.parse.ok)
        coverage = CoverageSummary(
            files_indexed=len(self.blobs), source_files_indexed=sum(1 for f in files if f.source), bytes_indexed=source_bytes,
            tree_truncated=self.s.tree_truncated or self.s.tree_capped > 0, graph_nodes=len(nodes), graph_edges=len(edges),
            source_files_analyzed=len(self.inspected), source_bytes_analyzed=inspected_bytes,
            source_lines_analyzed=sum(item.parse.line_count for item in self.inspected.values()),
            evidence_signals=len(self.evidence), evidence_truncated=self.evidence_truncated,
            source_fetch_failures=len(self.s.fetch_failures), parse_failures=parse_failures,
            cache_hits=sum(1 for item in self.inspected.values() if item.cached),
            evidence_mode='parsed source + import graph + GitHub tree metadata' if self.inspected else 'GitHub tree metadata only',
        )
        issues, suggestions = self.findings()
        self._time('report', started)

        diagnostics = dict(diagnostics or {})
        diagnostics['engine_ms'] = dict(self.timings)
        parser_stats: dict[str, dict[str, float]] = {}
        for item in self.inspected.values():
            stats = parser_stats.setdefault(item.parse.parser, {'files': 0, 'failures': 0, 'cached': 0, 'parse_ms': 0.0, 'lines': 0})
            stats['files'] += 1
            stats['failures'] += 0 if item.parse.ok else 1
            stats['cached'] += 1 if item.cached else 0
            stats['parse_ms'] = round(stats['parse_ms'] + item.parse_ms, 2)
            stats['lines'] += item.parse.line_count
        diagnostics['parsers'] = dict(sorted(parser_stats.items()))
        diagnostics['graph'] = {
            'nodes': len(names), 'edges': self.graph.edge_count, 'components': len(self.condensation.members),
            'cyclic_components': len(self.cycle_groups), 'layers': self.layer_count,
            'largest_cycle': max((len(c) for c in self.cycle_groups), default=0),
            'reachability_batch_width': reachability_batch_width(len(names), len(self.condensation.members), 32 * 1024 * 1024),
        }
        diagnostics['external_packages'] = sorted({pkg for pkgs in self.external_imports.values() for pkg in pkgs})

        return AnalysisResult(
            session_id=self.session_id, repo_url=self.s.repo_url, ref=self.s.ref, commit_sha=self.s.commit_sha,
            default_branch=self.s.default_branch, demo=self.demo, score=score, score_breakdown=breakdown,
            architecture=self.architecture(), entry_points=self.entry_points(), data_flows=self.data_flows(),
            privilege_issues=issues, suggestions=suggestions, file_risks=file_risks, file_metrics=file_metrics,
            topology_nodes=topology_nodes, topology_edges=topology_edges, source_evidence=self.evidence,
            attack_paths=self.paths, coverage=coverage, files=files, graph=graph, modules=self.modules,
            limitations=self.limitations(coverage), diagnostics=diagnostics,
        )

    def topology(self, metrics: list[FileMetric], graph_total: int) -> tuple[list[TopologyNode], list[TopologyEdge]]:
        """The v0.3 core -> component -> file view, kept for API consumers."""
        nodes = [TopologyNode(id='repo:core', label=self.s.repo or 'repository', kind='core',
                              size_bytes=sum(m.size_bytes for m in metrics), source_analyzed=bool(self.inspected),
                              evidence_count=len(self.evidence))]
        edges: list[TopologyEdge] = []
        by_component: dict[str, list[FileMetric]] = defaultdict(list)
        for metric in metrics:
            by_component[metric.component].append(metric)
        dependents = {name: self.dependents[i] for i, name in enumerate(self.graph.names)}
        included: set[str] = set()
        ordered = sorted(by_component.items(), key=lambda kv: (-max(m.risk_score for m in kv[1]), kv[0]))[:9]
        for component, members in ordered:
            top = max(m.risk_score for m in members)
            nodes.append(TopologyNode(
                id=f'component:{component}', label=component, kind='component', component=component,
                size_bytes=sum(m.size_bytes for m in members), risk_score=top, severity=risk.severity_for(top),
                source_analyzed=any(m.source_analyzed for m in members), evidence_count=sum(m.evidence_count for m in members),
            ))
            edges.append(TopologyEdge(source='repo:core', target=f'component:{component}', relation='contains', severity=risk.severity_for(top)))
            for metric in sorted(members, key=lambda m: (-m.risk_score, m.path))[:9]:
                included.add(metric.path)
                nodes.append(TopologyNode(
                    id=f'file:{metric.path}', label=posixpath.basename(metric.path), kind='file', component=component,
                    path=metric.path, size_bytes=metric.size_bytes, risk_score=metric.risk_score, severity=metric.severity,
                    blast_radius=round(100 * dependents.get(metric.path, 0) / graph_total), issues=metric.issues[:4],
                    source_analyzed=metric.source_analyzed, evidence_count=metric.evidence_count,
                ))
                edges.append(TopologyEdge(source=f'component:{component}', target=f'file:{metric.path}', relation='contains', severity=metric.severity))
        severity = {m.path: m.severity for m in metrics}
        for source, target in sorted(self.edges):
            if source in included and target in included:
                edges.append(TopologyEdge(source=f'file:{source}', target=f'file:{target}', relation='import', severity=severity.get(target, 'low')))
        for path in self._entry_files():
            if path in included:
                edges.append(TopologyEdge(source='repo:core', target=f'file:{path}', relation='entry', severity=severity.get(path, 'low')))
        return nodes, edges

    def limitations(self, coverage: CoverageSummary) -> list[str]:
        notes = []
        if self.s.empty_repository:
            notes.append('The repository has no commits; there is nothing to analyse.')
        if self.s.tree_truncated:
            notes.append('GitHub returned a truncated tree. Files beyond the truncation point are absent from every view.')
        if self.s.tree_capped:
            notes.append(f'{self.s.tree_capped} tree entries beyond the configured limit were dropped.')
        uninspected = sum(1 for e in self.blobs if is_source(e['path']) and int(e.get('size') or 0) > 0 and e['path'] not in self.inspected)
        if uninspected > 0:
            notes.append(
                f'{uninspected} of {coverage.source_files_indexed} source files were not inspected '
                '(source budget or per-file size limit). Their imports and evidence are unknown.'
            )
        pattern_only = sorted({i.language for i in self.inspected.values() if i.parse.parser == 'pattern' and i.parse.ok})
        if pattern_only:
            notes.append(f'{", ".join(pattern_only)} files were scanned with line patterns only; imports are not resolved for them.')
        if coverage.parse_failures:
            notes.append(f'{coverage.parse_failures} files failed to parse and fell back to line patterns.')
        if self.s.fetch_failures:
            notes.append(f'{len(self.s.fetch_failures)} selected files could not be downloaded.')
        if self.evidence_truncated:
            notes.append(f'{self.evidence_truncated} lower-severity evidence rows were dropped by the {MAX_EVIDENCE}-row cap.')
        dropped = sum(i.parse.signals_dropped for i in self.inspected.values())
        if dropped:
            notes.append(f'{dropped} repeated signals were dropped by the per-file, per-category cap.')
        notes.append('Missing authentication or validation evidence is not proof that protection is absent; it may live in middleware or deeper calls.')
        notes.append('Import edges show static references between modules, not executed paths.')
        notes.append('Dependency (package) risk is not assessed.')
        return notes


def build_report(snapshot: ScanSnapshot, session_id: str, demo: bool = False, diagnostics: dict | None = None) -> AnalysisResult:
    return ReportBuilder(snapshot, session_id, demo).build(diagnostics)
