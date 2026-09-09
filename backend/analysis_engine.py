"""Deterministic repository and source-assisted security analysis."""

import logging
from typing import Any, Dict, List, Tuple

try:
    from .schemas import (
        ArchitectureComponent, AttackPath, CoverageSummary, DataFlow, EntryPoint,
        FileMetric, FileRisk, PrivilegeIssue, RefactorSuggestion, RiskLevel,
        ScoreBreakdown, SourceEvidence, TopologyEdge, TopologyNode,
    )
    from .source_intelligence import inspect_sources
except ImportError:
    from schemas import (
        ArchitectureComponent, AttackPath, CoverageSummary, DataFlow, EntryPoint,
        FileMetric, FileRisk, PrivilegeIssue, RefactorSuggestion, RiskLevel,
        ScoreBreakdown, SourceEvidence, TopologyEdge, TopologyNode,
    )
    from source_intelligence import inspect_sources

logger = logging.getLogger(__name__)

SOURCE_EXTENSIONS = (
    '.py', '.js', '.jsx', '.ts', '.tsx', '.java', '.go', '.rs', '.cpp', '.c',
    '.cs', '.php', '.rb', '.sql', '.kt', '.swift',
)
IGNORED_EXTENSIONS = {
    '.md', '.png', '.jpg', '.jpeg', '.gif', '.svg', '.webp', '.ico', '.pdf',
    '.txt', '.map', '.lock', '.css', '.scss', '.sass', '.less', '.html',
}
IGNORED_FILENAMES = {
    'package.json', 'package-lock.json', 'yarn.lock', 'pnpm-lock.yaml',
    'tsconfig.json', 'tsconfig.app.json', 'tsconfig.node.json',
    'vite.config.js', 'vite.config.ts', 'eslint.config.js', 'eslint.config.ts',
}


class AnalysisEngine:
    """Map structure, inspect selected source, and build an explainable report."""

    def __init__(self, repo_snapshot: Dict[str, Any]):
        self.repo = repo_snapshot
        self.source = inspect_sources(repo_snapshot)
        self.source_profiles: Dict[str, Dict[str, Any]] = self.source['profiles']

        self.components: List[ArchitectureComponent] = []
        self.entry_points: List[EntryPoint] = []
        self.data_flows: List[DataFlow] = []
        self.privilege_issues: List[PrivilegeIssue] = []
        self.suggestions: List[RefactorSuggestion] = []
        self.file_risks: List[FileRisk] = []
        self.file_metrics: List[FileMetric] = []
        self.topology_nodes: List[TopologyNode] = []
        self.topology_edges: List[TopologyEdge] = []
        self.source_evidence: List[SourceEvidence] = []
        self.attack_paths: List[AttackPath] = []
        self.coverage = CoverageSummary()
        self.score_breakdown = ScoreBreakdown(
            authentication=50,
            authorization=50,
            input_validation=50,
            data_exposure=50,
            dependency_risk=50,
        )

    def run_analysis(self) -> Dict[str, Any]:
        logger.info('Starting source-assisted analysis pipeline')
        self._materialize_source_intelligence()
        self._map_architecture()
        self._identify_entry_points()
        self._trace_data_flows()
        self._detect_privilege_issues()
        self._generate_suggestions()
        self._score_files()
        self._build_file_metrics()
        self._build_topology()
        logger.info('Analysis complete')
        return self.to_dict()

    def _materialize_source_intelligence(self):
        self.source_evidence = [SourceEvidence(**item) for item in self.source['evidence']]
        self.attack_paths = [AttackPath(**item) for item in self.source['attack_paths']]

    def _map_architecture(self):
        components = self.repo.get('components', {})
        archetypes = {
            'auth': ('Authentication & Authorization', RiskLevel.CRITICAL),
            'database': ('Data Access & Persistence', RiskLevel.CRITICAL),
            'api': ('API Routes & Handlers', RiskLevel.HIGH),
            'admin': ('Admin Panel & Management', RiskLevel.CRITICAL),
            'ui': ('UI/Frontend Client', RiskLevel.MEDIUM),
            'external': ('External Integrations', RiskLevel.HIGH),
            'core': ('Core Application Logic', RiskLevel.MEDIUM),
        }
        has_auth = bool(components.get('auth'))

        for role, files in components.items():
            if not files:
                continue
            desc, risk = archetypes.get(role, (role.title(), RiskLevel.MEDIUM))
            if role == 'api' and not has_auth:
                risk = RiskLevel.HIGH
            self.components.append(ArchitectureComponent(
                name=role,
                files=files[:16],
                desc=desc,
                risk_level=risk,
                external_interface=role in {'api', 'admin', 'external'},
            ))

    def _identify_entry_points(self):
        candidates = list(self.repo.get('entry_point_candidates', []))
        source_route_files = [path for path, profile in self.source_profiles.items() if profile['routes']]
        ordered = list(dict.fromkeys(candidates + source_route_files))

        for path in ordered:
            if self._should_skip_file(path):
                continue
            profile = self.source_profiles.get(path)
            auth = self._auth_method(profile) if profile else self._auth_from_path(path)
            risk = RiskLevel.LOW if auth else RiskLevel.MEDIUM
            handler = path.rsplit('/', 1)[-1].rsplit('.', 1)[0]
            inputs = ['http'] if (profile and profile['routes']) or '/api/' in path.lower() else []
            self.entry_points.append(EntryPoint(
                path=path,
                handler=handler,
                auth_method=auth,
                risk_level=risk,
                input_types=inputs,
            ))

        if not self.entry_points and any(component.name == 'api' for component in self.components):
            logger.warning('API component detected but no entry point was identified')

    def _trace_data_flows(self):
        # Source-assisted paths take precedence because they use resolved local imports.
        for path in self.attack_paths:
            if not path.sink or len(path.steps) < 1:
                continue
            self.data_flows.append(DataFlow(
                source=path.entry_file,
                sink=path.sink,
                validation_present=path.validation_observed,
                risk_level=path.severity,
                intermediate_steps=path.steps[1:-1],
            ))

        if self.data_flows or self.source_profiles:
            return

        # Structural fallback for repositories where source blobs were unavailable.
        api_files = [f for c in self.components if c.name == 'api' for f in c.files]
        db_files = [f for c in self.components if c.name == 'database' for f in c.files]
        for api_file in api_files[:3]:
            for db_file in db_files[:2]:
                self.data_flows.append(DataFlow(
                    source=api_file,
                    sink=db_file,
                    validation_present=False,
                    risk_level=RiskLevel.HIGH,
                    intermediate_steps=[],
                ))

    def _detect_privilege_issues(self):
        issues: List[PrivilegeIssue] = []
        reviewed_without_auth = [
            path for path in self.attack_paths
            if not path.auth_observed and path.entry_file in self.source_profiles
        ]
        if reviewed_without_auth:
            issues.append(PrivilegeIssue(
                component='entry_points',
                issue=f'Authentication signal not observed in {len(reviewed_without_auth)} inspected entry files',
                severity=RiskLevel.MEDIUM,
                rationale='The selected entry files were inspected directly. Middleware may still be applied elsewhere, so this remains a review target rather than a confirmed bypass.',
                affected_entry_points=[item.entry_file for item in reviewed_without_auth[:12]],
                remediation_effort='low',
            ))

        dangerous = [item for item in self.source_evidence if item.category == 'dangerous']
        if dangerous:
            issues.append(PrivilegeIssue(
                component='source_execution',
                issue=f'{len(dangerous)} high-risk execution/deserialization signals observed in source',
                severity=RiskLevel.HIGH,
                rationale='These constructs can become high-impact sinks when user-controlled data reaches them. Review the surrounding data origin and restrictions.',
                affected_entry_points=sorted({item.path for item in dangerous})[:12],
                remediation_effort='medium',
            ))

        secrets = [item for item in self.source_evidence if item.category == 'secret']
        if secrets:
            issues.append(PrivilegeIssue(
                component='configuration',
                issue=f'{len(secrets)} credential-like literals observed in inspected source',
                severity=RiskLevel.CRITICAL,
                rationale='The displayed evidence is redacted. Rotate any real exposed credential and move secrets into an appropriate secret store or environment configuration.',
                affected_entry_points=sorted({item.path for item in secrets})[:12],
                remediation_effort='medium',
            ))

        weak_paths = [p for p in self.attack_paths if p.sink and not p.validation_observed]
        if weak_paths:
            issues.append(PrivilegeIssue(
                component='data_flow',
                issue=f'Validation signal not observed on {len(weak_paths)} source-assisted entry-to-sink paths',
                severity=RiskLevel.HIGH,
                rationale='NOESIS inspected the entry files and resolved local imports toward sensitive sinks. Validation may exist deeper in the call chain, so verify these paths before treating them as exploitable.',
                affected_entry_points=[p.entry_file for p in weak_paths[:12]],
                remediation_effort='medium',
            ))

        self.privilege_issues = issues

    def _generate_suggestions(self):
        suggestions: List[RefactorSuggestion] = []
        secrets = sorted({item.path for item in self.source_evidence if item.category == 'secret'})
        dangerous = sorted({item.path for item in self.source_evidence if item.category == 'dangerous'})
        no_auth = sorted({p.entry_file for p in self.attack_paths if not p.auth_observed})
        no_validation = sorted({p.entry_file for p in self.attack_paths if p.sink and not p.validation_observed})

        if secrets:
            suggestions.append(RefactorSuggestion(
                reason='Credential-like string literals were observed in inspected source',
                recommendation='Confirm whether the literals are real credentials, rotate exposed values, and load secrets from an environment or secret manager',
                impacted_files=secrets,
                code_example='token = os.getenv("SERVICE_TOKEN")',
                severity=RiskLevel.CRITICAL,
                effort='medium',
            ))
        if dangerous:
            suggestions.append(RefactorSuggestion(
                reason='Execution or unsafe deserialization primitives were observed in source',
                recommendation='Trace all inputs reaching these sinks and replace dynamic execution/deserialization with constrained APIs where possible',
                impacted_files=dangerous,
                code_example='subprocess.run(["tool", safe_arg], check=True)',
                severity=RiskLevel.HIGH,
                effort='medium',
            ))
        if no_auth:
            suggestions.append(RefactorSuggestion(
                reason='Authentication guards were not observed in some inspected entry files',
                recommendation='Verify router/application middleware first; where protection is actually missing, apply one shared authentication guard at the boundary',
                impacted_files=no_auth,
                code_example='@router.get("/account")\n@require_auth\ndef account(): ...',
                severity=RiskLevel.MEDIUM,
                effort='low',
            ))
        if no_validation:
            suggestions.append(RefactorSuggestion(
                reason='Validation signals were not observed before one or more sensitive source-assisted sinks',
                recommendation='Validate structured input at the request boundary and keep parameterization/escaping at the sink',
                impacted_files=no_validation,
                code_example='payload = RequestModel.model_validate(body)',
                severity=RiskLevel.HIGH,
                effort='medium',
            ))
        self.suggestions = suggestions[:8]

    def _score_files(self):
        all_files = set()
        for files in self.repo.get('components', {}).values():
            all_files.update(files)
        all_files.update(self.repo.get('critical_files', []))
        all_files.update(self.source_profiles)
        all_files.update(ep.path for ep in self.entry_points)

        path_scores = {path.entry_file: path.risk_score for path in self.attack_paths}
        evidence_by_path: Dict[str, List[SourceEvidence]] = {}
        for item in self.source_evidence:
            evidence_by_path.setdefault(item.path, []).append(item)

        scored: List[Tuple[str, int, List[str], RiskLevel]] = []
        for path in all_files:
            if self._should_skip_file(path):
                continue
            score = 18
            issues: List[str] = []
            lower = path.lower()

            if any(word in lower for word in ('admin', 'auth', 'permission')):
                score += 14
            if any(word in lower for word in ('db', 'query', 'sql', 'migration')):
                score += 18
            if path in self.repo.get('entry_point_candidates', []):
                score += 10

            categories = {item.category for item in evidence_by_path.get(path, [])}
            if 'secret' in categories:
                score += 45; issues.append('Credential-like literal observed in source')
            if 'dangerous' in categories:
                score += 34; issues.append('Execution/deserialization sink observed in source')
            if 'database' in categories:
                score += 16; issues.append('Database operation observed in source')
            if 'external' in categories:
                score += 10; issues.append('Outbound network operation observed in source')
            if 'route' in categories:
                score += 9; issues.append('HTTP route observed in source')
            if 'auth' in categories:
                score -= 5
            if 'validation' in categories:
                score -= 4

            if path in path_scores:
                score = max(score, path_scores[path])
                issues.append('Source-assisted entry path reaches a sensitive sink' if any(p.entry_file == path and p.sink for p in self.attack_paths) else 'Source-assisted entry path reviewed')

            score = max(0, min(score, 100))
            severity = self._severity_for_score(score)
            scored.append((path, score, list(dict.fromkeys(issues))[:5], severity))

        scored.sort(key=lambda row: row[1], reverse=True)
        self.file_risks = [
            FileRisk(path=path, risk_score=score, issues=issues, severity=severity, language=self._detect_language(path))
            for path, score, issues, severity in scored[:40]
        ]

    def _build_file_metrics(self):
        risks = {item.path: item for item in self.file_risks}
        component_by_path: Dict[str, str] = {}
        for component, paths in self.repo.get('components', {}).items():
            for path in paths:
                component_by_path.setdefault(path, component)

        metrics: List[FileMetric] = []
        source_count = 0
        bytes_indexed = 0
        for item in self.repo.get('files', []):
            path = item.get('path', '')
            if self._should_skip_file(path) or not path.lower().endswith(SOURCE_EXTENSIONS):
                continue
            source_count += 1
            size = max(int(item.get('size') or 0), 0)
            bytes_indexed += size
            risk = risks.get(path)
            profile = self.source_profiles.get(path)
            metrics.append(FileMetric(
                path=path,
                size_bytes=size,
                estimated_loc=max(1, round(size / 38)) if size else 0,
                exact_loc=profile['exact_loc'] if profile else None,
                source_analyzed=profile is not None,
                import_count=len(profile['resolved_imports']) if profile else 0,
                evidence_count=len(profile['evidence']) if profile else 0,
                language=self._detect_language(path),
                component=component_by_path.get(path, 'core'),
                risk_score=risk.risk_score if risk else 18,
                severity=risk.severity if risk else RiskLevel.LOW,
                issues=risk.issues if risk else [],
            ))

        metrics.sort(key=lambda item: (item.risk_score, item.evidence_count, item.size_bytes), reverse=True)
        self.file_metrics = metrics[:160]
        self.coverage = CoverageSummary(
            files_indexed=len(self.repo.get('files', [])),
            source_files_indexed=source_count,
            bytes_indexed=bytes_indexed,
            tree_truncated=bool(self.repo.get('tree_truncated')),
            source_files_analyzed=self.source['files_analyzed'],
            source_bytes_analyzed=self.source['bytes_analyzed'],
            source_lines_analyzed=self.source['lines_analyzed'],
            evidence_signals=len(self.source_evidence),
            source_fetch_failures=int(self.repo.get('source_fetch_failures') or 0),
            evidence_mode='source-assisted + repository structure + GitHub tree metadata' if self.source_profiles else 'repository structure + GitHub tree metadata',
        )

    def _build_topology(self):
        repo_name = self.repo.get('repo') or 'repository'
        overall = self._overall_structural_risk()
        nodes: List[TopologyNode] = [TopologyNode(
            id='repo:core', label=repo_name, kind='core', size_bytes=self.coverage.bytes_indexed,
            risk_score=overall, severity=self._severity_for_score(overall), blast_radius=100,
            source_analyzed=bool(self.source_profiles), evidence_count=len(self.source_evidence),
        )]
        edges: List[TopologyEdge] = []

        by_component: Dict[str, List[FileMetric]] = {}
        for metric in self.file_metrics:
            by_component.setdefault(metric.component, []).append(metric)

        important_paths = {step for path in self.attack_paths for step in path.steps}
        important_paths.update(source for source, target in self.source['import_edges'])
        important_paths.update(target for source, target in self.source['import_edges'])

        component_order = sorted(
            by_component.items(),
            key=lambda pair: max((f.risk_score for f in pair[1]), default=0) + min(sum(f.size_bytes for f in pair[1]) / 50000, 20),
            reverse=True,
        )[:9]

        included = set()
        for component, files in component_order:
            component_id = f'component:{component}'
            component_size = sum(file.size_bytes for file in files)
            component_risk = max((file.risk_score for file in files), default=18)
            component_evidence = sum(file.evidence_count for file in files)
            nodes.append(TopologyNode(
                id=component_id, label=component, kind='component', component=component,
                size_bytes=component_size, risk_score=component_risk,
                severity=self._severity_for_score(component_risk),
                blast_radius=min(95, 28 + len(files) * 3 + component_risk // 3),
                source_analyzed=any(file.source_analyzed for file in files),
                evidence_count=component_evidence,
            ))
            edges.append(TopologyEdge(source='repo:core', target=component_id, relation='contains', severity=self._severity_for_score(component_risk)))

            ranked = sorted(
                files,
                key=lambda file: (file.path in important_paths, file.source_analyzed, file.risk_score, file.evidence_count, file.size_bytes),
                reverse=True,
            )[:9]
            for metric in ranked:
                included.add(metric.path)
                nodes.append(TopologyNode(
                    id=f'file:{metric.path}', label=metric.path.rsplit('/', 1)[-1], kind='file',
                    component=component, path=metric.path, size_bytes=metric.size_bytes,
                    risk_score=metric.risk_score, severity=metric.severity,
                    blast_radius=min(100, 12 + metric.risk_score // 2 + metric.import_count * 3 + min(metric.size_bytes // 5000, 14)),
                    issues=metric.issues[:4], source_analyzed=metric.source_analyzed,
                    evidence_count=metric.evidence_count,
                ))
                edges.append(TopologyEdge(source=component_id, target=f'file:{metric.path}', relation='contains', severity=metric.severity))

        for source, target in self.source['import_edges']:
            if source in included and target in included:
                target_metric = next((item for item in self.file_metrics if item.path == target), None)
                edges.append(TopologyEdge(
                    source=f'file:{source}', target=f'file:{target}', relation='import',
                    severity=target_metric.severity if target_metric else RiskLevel.LOW,
                ))

        for path in self.attack_paths:
            if len(path.steps) < 2:
                continue
            for source, target in zip(path.steps, path.steps[1:]):
                if source in included and target in included:
                    edges.append(TopologyEdge(source=f'file:{source}', target=f'file:{target}', relation='flow', severity=path.severity))

        for entry in self.entry_points:
            if entry.path in included:
                edges.append(TopologyEdge(source='repo:core', target=f'file:{entry.path}', relation='entry', severity=entry.risk_level))

        self.topology_nodes = nodes[:78]
        valid = {node.id for node in self.topology_nodes}
        unique = {}
        for edge in edges:
            if edge.source not in valid or edge.target not in valid:
                continue
            unique[(edge.source, edge.target, edge.relation)] = edge
        self.topology_edges = list(unique.values())[:150]
        self.coverage.graph_nodes = len(self.topology_nodes)
        self.coverage.graph_edges = len(self.topology_edges)

    def _overall_structural_risk(self) -> int:
        if not self.file_risks:
            return 20
        top = sorted((item.risk_score for item in self.file_risks), reverse=True)[:10]
        return min(100, round(sum(top) / len(top)))

    def _auth_method(self, profile: Dict[str, Any] | None) -> str | None:
        if not profile or not profile.get('auth_observed'):
            return None
        evidence = ' '.join(item['evidence'].lower() for item in profile['evidence'] if item['category'] == 'auth')
        if any(word in evidence for word in ('jwt', 'bearer', 'token')):
            return 'token'
        if any(word in evidence for word in ('session', 'passport')):
            return 'session'
        return 'source-guard'

    @staticmethod
    def _auth_from_path(path: str) -> str | None:
        lower = path.lower()
        if any(word in lower for word in ('jwt', 'token', 'bearer')):
            return 'token'
        if any(word in lower for word in ('session', 'cookie')):
            return 'session'
        if any(word in lower for word in ('oauth', 'oidc')):
            return 'oauth'
        return None

    @staticmethod
    def _severity_for_score(score: int) -> RiskLevel:
        if score >= 80:
            return RiskLevel.CRITICAL
        if score >= 60:
            return RiskLevel.HIGH
        if score >= 40:
            return RiskLevel.MEDIUM
        return RiskLevel.LOW

    @staticmethod
    def _detect_language(path: str) -> str:
        mapping = {
            '.py': 'Python', '.js': 'JavaScript', '.jsx': 'JavaScript',
            '.ts': 'TypeScript', '.tsx': 'TypeScript', '.java': 'Java', '.go': 'Go',
            '.rs': 'Rust', '.cpp': 'C++', '.c': 'C', '.cs': 'C#', '.rb': 'Ruby',
            '.php': 'PHP', '.sql': 'SQL', '.kt': 'Kotlin', '.swift': 'Swift',
        }
        lower = path.lower()
        for ext, language in mapping.items():
            if lower.endswith(ext):
                return language
        return 'Unknown'

    @staticmethod
    def _should_skip_file(path: str) -> bool:
        lower = path.lower()
        filename = lower.split('/')[-1]
        if filename in IGNORED_FILENAMES:
            return True
        if any(part in f'/{lower}' for part in ('/.next/', '/node_modules/', '/dist/', '/build/', '/coverage/', '/docs/', '/documentation/', '/screenshots/', '/public/', '/assets/')):
            return True
        return any(lower.endswith(ext) for ext in IGNORED_EXTENSIONS)

    def to_dict(self) -> Dict[str, Any]:
        return {
            'components': [item.model_dump() for item in self.components],
            'entry_points': [item.model_dump() for item in self.entry_points],
            'data_flows': [item.model_dump() for item in self.data_flows],
            'privilege_issues': [item.model_dump() for item in self.privilege_issues],
            'suggestions': [item.model_dump() for item in self.suggestions],
            'file_risks': [item.model_dump() for item in self.file_risks],
            'score_breakdown': self.score_breakdown.model_dump(),
            'file_metrics': [item.model_dump() for item in self.file_metrics],
            'topology_nodes': [item.model_dump() for item in self.topology_nodes],
            'topology_edges': [item.model_dump() for item in self.topology_edges],
            'source_evidence': [item.model_dump() for item in self.source_evidence],
            'attack_paths': [item.model_dump() for item in self.attack_paths],
            'coverage': self.coverage.model_dump(),
        }
