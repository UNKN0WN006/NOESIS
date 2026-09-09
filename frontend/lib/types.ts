export type Severity = 'critical' | 'high' | 'medium' | 'low'
export type Confidence = 'high' | 'medium' | 'low'

export type AnalysisResult = {
  session_id: string
  repo_url: string
  score: number
  score_breakdown: Record<string, number>
  architecture: ArchitectureNode[]
  entry_points: EntryPoint[]
  data_flows: DataFlow[]
  privilege_issues: PrivilegeIssue[]
  suggestions: Suggestion[]
  file_risks: FileRisk[]
  file_metrics: FileMetric[]
  topology_nodes: TopologyNode[]
  topology_edges: TopologyEdge[]
  source_evidence: SourceEvidence[]
  attack_paths: AttackPath[]
  coverage: CoverageSummary
  created_at: string
}

export type ArchitectureNode = { name: string; files: string[]; desc: string; risk_level?: Severity | null }
export type EntryPoint = { path: string; handler: string; auth?: string | null; risk_level?: Severity | null }
export type DataFlow = { from: string; to: string; validation: boolean; risk_level?: Severity | null; intermediate_steps?: string[] }
export type PrivilegeIssue = { component: string; issue: string; severity?: Severity | null; rationale?: string }
export type Suggestion = { why: string; fix: string; files: string[]; code_snippet?: string | null; severity: Severity; effort: string }
export type FileRisk = { path: string; risk_score: number; issues: string[]; severity: Severity; language?: string | null }

export type FileMetric = {
  path: string
  size_bytes: number
  estimated_loc: number
  exact_loc?: number | null
  source_analyzed: boolean
  import_count: number
  evidence_count: number
  language?: string | null
  component: string
  risk_score: number
  severity: Severity
  issues: string[]
}

export type TopologyNode = {
  id: string
  label: string
  kind: 'core' | 'component' | 'file'
  component?: string | null
  path?: string | null
  size_bytes: number
  risk_score: number
  severity: Severity
  blast_radius: number
  issues: string[]
  source_analyzed: boolean
  evidence_count: number
}

export type TopologyEdge = { source: string; target: string; relation: 'contains' | 'flow' | 'entry' | 'import'; severity: Severity }

export type SourceEvidence = {
  path: string
  line: number
  category: 'route' | 'auth' | 'validation' | 'database' | 'external' | 'secret' | 'dangerous' | 'config'
  title: string
  evidence: string
  severity: Severity
  confidence: Confidence
}

export type AttackPath = {
  entry_file: string
  route?: string | null
  method?: string | null
  steps: string[]
  sink?: string | null
  sink_type?: 'database' | 'external' | 'dangerous' | null
  auth_observed: boolean
  validation_observed: boolean
  risk_score: number
  severity: Severity
  confidence: Confidence
  rationale: string
}

export type CoverageSummary = {
  files_indexed: number
  source_files_indexed: number
  bytes_indexed: number
  tree_truncated: boolean
  graph_nodes: number
  graph_edges: number
  source_files_analyzed: number
  source_bytes_analyzed: number
  source_lines_analyzed: number
  evidence_signals: number
  source_fetch_failures: number
  evidence_mode: string
}
