"""
Data models for NOESIS analysis pipeline.
Pydantic schemas define API contracts and serialized analysis shapes.
"""

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator
from typing import List, Optional, Literal
from datetime import UTC, datetime
from enum import Enum


class RiskLevel(str, Enum):
    """Risk severity classification."""
    CRITICAL = "critical"
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


class AnalysisStatus(str, Enum):
    """Analysis session lifecycle state."""
    QUEUED = "queued"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


class AnalyzeRequest(BaseModel):
    """Frontend analysis initiation request."""
    repo_url: HttpUrl = Field(..., description="GitHub repository URL")

    @field_validator('repo_url')
    @classmethod
    def validate_github_url(cls, value: HttpUrl):
        """Accept only HTTPS GitHub repository URLs."""
        if value.scheme != 'https' or value.host not in {'github.com', 'www.github.com'}:
            raise ValueError('Must be an HTTPS GitHub repository URL')

        parts = [part for part in value.path.split('/') if part]
        if len(parts) != 2 or value.query or value.fragment:
            raise ValueError('URL must point directly to a GitHub repository')
        return value


class LogEntry(BaseModel):
    """Analysis execution log record."""
    timestamp: datetime = Field(default_factory=lambda: datetime.now(UTC))
    level: str = Field(..., description="Log level: info, debug, warn, error")
    message: str


class ArchitectureComponent(BaseModel):
    """Architectural module in the repository."""
    name: str
    files: List[str] = Field(default_factory=list)
    description: str = Field(alias="desc")
    risk_level: RiskLevel = RiskLevel.LOW
    external_interface: bool = False
    depends_on: List[str] = Field(default_factory=list)

    model_config = ConfigDict(populate_by_name=True)


class EntryPoint(BaseModel):
    """External-facing access route (HTTP, CLI, webhook)."""
    path: str
    handler: str
    auth_method: Optional[str] = Field(None, alias="auth")
    risk_level: RiskLevel = RiskLevel.LOW
    input_types: List[str] = Field(default_factory=list)
    
    model_config = ConfigDict(populate_by_name=True)


class DataFlow(BaseModel):
    """Input-to-storage trace through the codebase."""
    source: str = Field(..., alias="from")
    sink: str = Field(..., alias="to")
    validation_present: bool = Field(..., alias="validation")
    risk_level: RiskLevel = RiskLevel.LOW
    intermediate_steps: List[str] = Field(default_factory=list)
    
    model_config = ConfigDict(populate_by_name=True)


class PrivilegeIssue(BaseModel):
    """Authorization boundary violation or privilege escalation risk."""
    component: str
    issue: str
    severity: RiskLevel
    rationale: str
    affected_entry_points: List[str] = Field(default_factory=list)
    remediation_effort: str = Field(default="medium")


class RefactorSuggestion(BaseModel):
    """Actionable remediation with priority and implementation guidance."""
    reason: str = Field(..., alias="why")
    recommendation: str = Field(..., alias="fix")
    impacted_files: List[str] = Field(..., alias="files")
    code_example: Optional[str] = Field(None, alias="code_snippet")
    severity: RiskLevel
    effort: str = Field(..., description="low, medium, or high effort")
    
    model_config = ConfigDict(populate_by_name=True)


class FileRisk(BaseModel):
    """Per-file risk profile and issues discovered."""
    path: str
    risk_score: int = Field(..., ge=0, le=100)
    issues: List[str] = Field(default_factory=list)
    severity: RiskLevel
    language: Optional[str] = None


class FileMetric(BaseModel):
    """Repository file footprint plus source-inspection coverage."""
    path: str
    size_bytes: int = Field(default=0, ge=0)
    estimated_loc: int = Field(default=0, ge=0)
    exact_loc: Optional[int] = Field(default=None, ge=0)
    source_analyzed: bool = False
    import_count: int = Field(default=0, ge=0)
    evidence_count: int = Field(default=0, ge=0)
    language: Optional[str] = None
    component: str = "core"
    risk_score: int = Field(default=0, ge=0, le=100)
    severity: RiskLevel = RiskLevel.LOW
    issues: List[str] = Field(default_factory=list)


class SourceEvidence(BaseModel):
    """A bounded source-level signal with a redacted supporting line."""
    path: str
    line: int = Field(..., ge=1)
    category: Literal["route", "auth", "validation", "database", "external", "secret", "dangerous", "config"]
    title: str
    evidence: str
    severity: RiskLevel = RiskLevel.LOW
    confidence: Literal["high", "medium", "low"] = "medium"


class AttackPath(BaseModel):
    """Source-assisted review path from an entry file toward a sensitive sink."""
    entry_file: str
    route: Optional[str] = None
    method: Optional[str] = None
    steps: List[str] = Field(default_factory=list)
    sink: Optional[str] = None
    sink_type: Optional[Literal["database", "external", "dangerous"]] = None
    auth_observed: bool = False
    validation_observed: bool = False
    risk_score: int = Field(default=0, ge=0, le=100)
    severity: RiskLevel = RiskLevel.LOW
    confidence: Literal["high", "medium", "low"] = "medium"
    rationale: str = ""


class TopologyNode(BaseModel):
    """A real repository, component, or file node in the system topology."""
    id: str
    label: str
    kind: Literal["core", "component", "file"]
    component: Optional[str] = None
    path: Optional[str] = None
    size_bytes: int = Field(default=0, ge=0)
    risk_score: int = Field(default=0, ge=0, le=100)
    severity: RiskLevel = RiskLevel.LOW
    blast_radius: int = Field(default=0, ge=0, le=100)
    issues: List[str] = Field(default_factory=list)
    source_analyzed: bool = False
    evidence_count: int = Field(default=0, ge=0)


class TopologyEdge(BaseModel):
    """Observed structural relationship used by the topology view."""
    source: str
    target: str
    relation: Literal["contains", "flow", "entry", "import"]
    severity: RiskLevel = RiskLevel.LOW


class CoverageSummary(BaseModel):
    """Explains what evidence is complete versus heuristic."""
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
    source_fetch_failures: int = 0
    evidence_mode: str = "repository-structure"


class ScoreBreakdown(BaseModel):
    """Multi-factor risk scoring dashboard."""
    authentication: int = Field(..., ge=0, le=100)
    authorization: int = Field(..., ge=0, le=100)
    input_validation: int = Field(..., ge=0, le=100)
    data_exposure: int = Field(..., ge=0, le=100)
    dependency_risk: int = Field(..., ge=0, le=100)


class AnalysisResult(BaseModel):
    """Complete security analysis report."""
    session_id: str
    repo_url: str
    score: int = Field(..., ge=0, le=100, description="Overall exploitability score")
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
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
    
    model_config = ConfigDict(
        json_encoders={datetime: lambda value: value.isoformat().replace('+00:00', 'Z')}
    )


class AnalysisProgress(BaseModel):
    """Progress update for the frontend polling loop."""
    session_id: str
    status: AnalysisStatus
    progress: int = Field(..., ge=0, le=100)
    stage: str
    log_lines: List[LogEntry] = Field(default_factory=list)
    error: Optional[str] = None


class AnalysisSession(BaseModel):
    """Session metadata and state tracking."""
    session_id: str
    repo_url: str
    status: AnalysisStatus
    progress: int = Field(default=0, ge=0, le=100)
    started_at: datetime
    completed_at: Optional[datetime] = None
    logs: List[LogEntry] = Field(default_factory=list)
    result: Optional[AnalysisResult] = None
    error: Optional[str] = None
