"""Wire models.

Field aliases (`desc`, `auth`, `from`, `to`, `validation`, `why`, `fix`,
`files`, `code_snippet`) are the v0.3 JSON contract and are kept. Results are
always serialised with `by_alias=True`.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime
from enum import Enum
from typing import Any, Dict, List, Literal, Optional
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator

SCHEMA_VERSION = 4

Severity = Literal['critical', 'high', 'medium', 'low']
Confidence = Literal['high', 'medium', 'low']
EvidenceCategory = Literal['route', 'auth', 'validation', 'database', 'external', 'secret', 'dangerous', 'config']
DetectionMethod = Literal['ast', 'lexer', 'pattern', 'path']
Provenance = Literal['noesis', 'bob']


class RiskLevel(str, Enum):
    CRITICAL = 'critical'
    HIGH = 'high'
    MEDIUM = 'medium'
    LOW = 'low'


class AnalysisStatus(str, Enum):
    QUEUED = 'queued'
    RUNNING = 'running'
    COMPLETED = 'completed'
    FAILED = 'failed'
    CANCELLED = 'cancelled'


TERMINAL_STATUSES = frozenset({AnalysisStatus.COMPLETED, AnalysisStatus.FAILED, AnalysisStatus.CANCELLED})

_NAME_RE = re.compile(r'^[A-Za-z0-9](?:[A-Za-z0-9._-]{0,99})$')
_REF_RE = re.compile(r'^[A-Za-z0-9._/-]{1,200}$')


def parse_github_url(value: str) -> tuple[str, str]:
    """Return (owner, repo) for https://github.com/<owner>/<repo>[.git][/].

    Anything else (SSH, sub-paths, queries, credentials, other hosts) is
    rejected so the URL cannot steer requests anywhere but the repository API.
    """
    if not isinstance(value, str) or len(value) > 300:
        raise ValueError('Repository URL must be a string of at most 300 characters')
    parts = urlsplit(value.strip())
    if parts.scheme != 'https' or parts.hostname not in {'github.com', 'www.github.com'}:
        raise ValueError('Use an HTTPS GitHub repository URL, for example https://github.com/org/repo')
    if parts.username or parts.password or parts.port or parts.query or parts.fragment:
        raise ValueError('Repository URL must not contain credentials, a port, a query or a fragment')
    segments = [segment for segment in parts.path.split('/') if segment]
    if len(segments) != 2:
        raise ValueError('URL must point at a repository root: https://github.com/<owner>/<repo>')
    owner, repo = segments[0], segments[1].removesuffix('.git')
    for name in (owner, repo):
        if not _NAME_RE.match(name) or '..' in name:
            raise ValueError(f'Invalid owner or repository name: {name!r}')
    return owner, repo


class AnalyzeRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')

    repo_url: str = Field(..., description='https://github.com/<owner>/<repo>')
    ref: Optional[str] = Field(None, description='Branch, tag or commit SHA. Defaults to the default branch.')

    @field_validator('repo_url')
    @classmethod
    def _validate_url(cls, value: str) -> str:
        owner, repo = parse_github_url(value)
        return f'https://github.com/{owner}/{repo}'

    @field_validator('ref')
    @classmethod
    def _validate_ref(cls, value: Optional[str]) -> Optional[str]:
        if value is None or value == '':
            return None
        if not _REF_RE.match(value) or '..' in value or value.startswith('/') or value.endswith('/'):
            raise ValueError('ref must be a branch, tag or commit SHA')
        return value


class LogEntry(BaseModel):
    timestamp: datetime
    level: Literal['debug', 'info', 'warn', 'error']
    message: str

    @field_serializer('timestamp')
    def _ts(self, value: datetime) -> str:
        return _iso(value)


class ArchitectureComponent(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    name: str
    files: List[str] = Field(default_factory=list)
    description: str = Field(alias='desc')
    risk_level: RiskLevel = RiskLevel.LOW
    external_interface: bool = False
    depends_on: List[str] = Field(default_factory=list)
    file_count: int = 0
    provenance: Provenance = 'noesis'


class EntryPoint(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    path: str
    handler: str
    auth_method: Optional[str] = Field(None, alias='auth')
    risk_level: RiskLevel = RiskLevel.LOW
    input_types: List[str] = Field(default_factory=list)
    routes: List[str] = Field(default_factory=list)
    provenance: Provenance = 'noesis'


class DataFlow(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    source: str = Field(..., alias='from')
    sink: str = Field(..., alias='to')
    validation_present: bool = Field(..., alias='validation')
    risk_level: RiskLevel = RiskLevel.LOW
    intermediate_steps: List[str] = Field(default_factory=list)
    basis: Literal['import-reachability', 'same-file', 'bob'] = 'import-reachability'


class PrivilegeIssue(BaseModel):
    component: str
    issue: str
    severity: RiskLevel
    rationale: str
    affected_entry_points: List[str] = Field(default_factory=list)
    remediation_effort: str = 'medium'
    provenance: Provenance = 'noesis'


class RefactorSuggestion(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    reason: str = Field(..., alias='why')
    recommendation: str = Field(..., alias='fix')
    impacted_files: List[str] = Field(..., alias='files')
    code_example: Optional[str] = Field(None, alias='code_snippet')
    severity: RiskLevel
    effort: str
    provenance: Provenance = 'noesis'


class FileRisk(BaseModel):
    path: str
    risk_score: int = Field(..., ge=0, le=100)
    issues: List[str] = Field(default_factory=list)
    severity: RiskLevel
    language: Optional[str] = None


class FileMetric(BaseModel):
    path: str
    size_bytes: int = Field(default=0, ge=0)
    estimated_loc: int = Field(default=0, ge=0)
    exact_loc: Optional[int] = Field(default=None, ge=0)
    source_analyzed: bool = False
    import_count: int = Field(default=0, ge=0)
    evidence_count: int = Field(default=0, ge=0)
    language: Optional[str] = None
    component: str = 'core'
    risk_score: int = Field(default=0, ge=0, le=100)
    severity: RiskLevel = RiskLevel.LOW
    issues: List[str] = Field(default_factory=list)


class SourceEvidence(BaseModel):
    id: str = ''
    path: str
    line: int = Field(..., ge=1)
    category: EvidenceCategory
    title: str
    evidence: str
    severity: RiskLevel = RiskLevel.LOW
    confidence: Confidence = 'medium'
    method: DetectionMethod = 'pattern'
    rule: str = ''


class AttackPath(BaseModel):
    """A review path: an entry file and sink evidence in a module it imports.

    The field name is kept for v0.3 compatibility. Import reachability is not
    evidence that the sink executes for requests to this entry.
    """

    entry_file: str
    route: Optional[str] = None
    method: Optional[str] = None
    steps: List[str] = Field(default_factory=list)
    sink: Optional[str] = None
    sink_type: Optional[Literal['database', 'external', 'dangerous']] = None
    sink_line: Optional[int] = None
    auth_observed: bool = False
    validation_observed: bool = False
    risk_score: int = Field(default=0, ge=0, le=100)
    severity: RiskLevel = RiskLevel.LOW
    confidence: Confidence = 'medium'
    rationale: str = ''
    basis: Literal['import-reachability', 'same-file'] = 'import-reachability'


class TopologyNode(BaseModel):
    id: str
    label: str
    kind: Literal['core', 'component', 'file']
    component: Optional[str] = None
    path: Optional[str] = None
    size_bytes: int = Field(default=0, ge=0)
    risk_score: int = Field(default=0, ge=0, le=100)
    severity: RiskLevel = RiskLevel.LOW
    # Share (0-100) of graph modules that transitively import this node.
    blast_radius: int = Field(default=0, ge=0, le=100)
    issues: List[str] = Field(default_factory=list)
    source_analyzed: bool = False
    evidence_count: int = Field(default=0, ge=0)


class TopologyEdge(BaseModel):
    source: str
    target: str
    relation: Literal['contains', 'entry', 'import']
    severity: RiskLevel = RiskLevel.LOW


class CoverageSummary(BaseModel):
    files_indexed: int = 0
    source_files_indexed: int = 0
    bytes_indexed: int = 0
    tree_truncated: bool = False
    graph_nodes: int = 0
    graph_edges: int = 0
    source_files_analyzed: int = 0
    source_bytes_analyzed: int = 0
    source_lines_analyzed: int = 0
    evidence_signals: int = 0
    evidence_truncated: int = 0
    source_fetch_failures: int = 0
    parse_failures: int = 0
    cache_hits: int = 0
    evidence_mode: str = 'repository-structure'


class ScoreBreakdown(BaseModel):
    authentication: int = Field(..., ge=0, le=100)
    authorization: int = Field(..., ge=0, le=100)
    input_validation: int = Field(..., ge=0, le=100)
    data_exposure: int = Field(..., ge=0, le=100)
    # Package versions are not resolved, so this factor is not assessed.
    dependency_risk: Optional[int] = Field(default=None, ge=0, le=100)
    basis: Dict[str, str] = Field(default_factory=dict)


class RepoFile(BaseModel):
    path: str
    size: int = Field(..., ge=0)
    sha: Optional[str] = None
    language: Optional[str] = None
    role: str = 'core'
    source: bool = False
    inspected: bool = False
    evidence: int = 0
    risk: int = 0


class GraphNode(BaseModel):
    id: str
    language: Optional[str] = None
    role: str = 'core'
    inspected: bool = False
    scc: int = -1
    layer: int = 0
    order: int = 0
    in_degree: int = 0
    out_degree: int = 0
    dependents: int = 0
    evidence: int = 0
    risk: int = 0


class GraphEdge(BaseModel):
    source: str
    target: str
    kinds: List[str]
    resolution: Literal['exact', 'alias', 'suffix']
    line: int = 0


class GraphPayload(BaseModel):
    nodes: List[GraphNode] = Field(default_factory=list)
    edges: List[GraphEdge] = Field(default_factory=list)
    cycles: List[List[str]] = Field(default_factory=list)
    layers: int = 0
    is_dag: bool = True


class ModuleImport(BaseModel):
    specifier: str
    line: int
    kind: str
    target: Optional[str] = None
    external: Optional[str] = None
    resolution: Optional[str] = None


class ModuleSymbol(BaseModel):
    name: str
    kind: str
    line: int
    end_line: Optional[int] = None
    exported: bool = False


class ModuleRoute(BaseModel):
    method: str
    path: Optional[str] = None
    line: int
    handler: Optional[str] = None


class ModuleOutline(BaseModel):
    path: str
    language: str
    parser: str
    parse_ok: bool
    parse_error: Optional[str] = None
    lines: int = 0
    cached: bool = False
    imports: List[ModuleImport] = Field(default_factory=list)
    symbols: List[ModuleSymbol] = Field(default_factory=list)
    routes: List[ModuleRoute] = Field(default_factory=list)
    signals_dropped: int = 0


class AnalysisResult(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    schema_version: int = SCHEMA_VERSION
    session_id: str
    repo_url: str
    ref: Optional[str] = None
    commit_sha: Optional[str] = None
    default_branch: Optional[str] = None
    demo: bool = False
    score: int = Field(..., ge=0, le=100, description='Review priority, not exploit likelihood')
    score_breakdown: ScoreBreakdown
    architecture: List[ArchitectureComponent] = Field(default_factory=list)
    entry_points: List[EntryPoint] = Field(default_factory=list)
    data_flows: List[DataFlow] = Field(default_factory=list)
    privilege_issues: List[PrivilegeIssue] = Field(default_factory=list)
    suggestions: List[RefactorSuggestion] = Field(default_factory=list)
    file_risks: List[FileRisk] = Field(default_factory=list)
    file_metrics: List[FileMetric] = Field(default_factory=list)
    topology_nodes: List[TopologyNode] = Field(default_factory=list)
    topology_edges: List[TopologyEdge] = Field(default_factory=list)
    source_evidence: List[SourceEvidence] = Field(default_factory=list)
    attack_paths: List[AttackPath] = Field(default_factory=list)
    coverage: CoverageSummary = Field(default_factory=CoverageSummary)
    files: List[RepoFile] = Field(default_factory=list)
    graph: GraphPayload = Field(default_factory=GraphPayload)
    modules: List[ModuleOutline] = Field(default_factory=list)
    limitations: List[str] = Field(default_factory=list)
    diagnostics: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    @field_serializer('created_at')
    def _created(self, value: datetime) -> str:
        return _iso(value)

    def to_wire(self) -> dict:
        return self.model_dump(mode='json', by_alias=True)


class ScanStats(BaseModel):
    files_total: int = 0
    files_selected: int = 0
    files_inspected: int = 0
    cache_hits: int = 0
    parse_failures: int = 0
    fetch_failures: int = 0
    requests: int = 0
    retries: int = 0
    rate_limit_remaining: Optional[int] = None
    elapsed_ms: int = 0


class AnalysisProgress(BaseModel):
    session_id: str
    repo_url: str = ''
    status: AnalysisStatus
    progress: int = Field(..., ge=0, le=100)
    stage: str
    log_lines: List[LogEntry] = Field(default_factory=list)
    error: Optional[str] = None
    stats: ScanStats = Field(default_factory=ScanStats)
    demo: bool = False


def _iso(value: datetime) -> str:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.astimezone(UTC).isoformat().replace('+00:00', 'Z')
