// Wire types for the NOESIS API (schema_version 4). Field names follow the
// JSON exactly, including the v0.3 aliases (`desc`, `from`, `to`, `why`, ...).

export type Severity = 'critical' | 'high' | 'medium' | 'low'
export type Confidence = 'high' | 'medium' | 'low'
export type Category = 'route' | 'auth' | 'validation' | 'database' | 'external' | 'secret' | 'dangerous' | 'config'
export type ScanStatus = 'queued' | 'running' | 'completed' | 'failed' | 'cancelled'

export interface RepoFile {
  path: string
  size: number
  sha: string | null
  language: string | null
  role: string
  source: boolean
  inspected: boolean
  evidence: number
  risk: number
}

export interface GraphNode {
  id: string
  language: string | null
  role: string
  inspected: boolean
  scc: number
  layer: number
  order: number
  in_degree: number
  out_degree: number
  dependents: number
  evidence: number
  risk: number
}

export interface GraphEdge {
  source: string
  target: string
  kinds: string[]
  resolution: 'exact' | 'alias' | 'suffix'
  line: number
}

export interface Evidence {
  id: string
  path: string
  line: number
  category: Category
  title: string
  evidence: string
  severity: Severity
  confidence: Confidence
  method: 'ast' | 'lexer' | 'pattern' | 'path'
  rule: string
}

export interface ReviewPath {
  entry_file: string
  route: string | null
  method: string | null
  steps: string[]
  sink: string | null
  sink_type: 'database' | 'external' | 'dangerous' | null
  sink_line: number | null
  auth_observed: boolean
  validation_observed: boolean
  risk_score: number
  severity: Severity
  confidence: Confidence
  rationale: string
  basis: 'import-reachability' | 'same-file'
}

export interface ModuleOutline {
  path: string
  language: string
  parser: string
  parse_ok: boolean
  parse_error: string | null
  lines: number
  cached: boolean
  imports: { specifier: string; line: number; kind: string; target: string | null; external: string | null; resolution: string | null }[]
  symbols: { name: string; kind: string; line: number; end_line: number | null; exported: boolean }[]
  routes: { method: string; path: string | null; line: number; handler: string | null }[]
  signals_dropped: number
}

export interface Coverage {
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
  evidence_truncated: number
  source_fetch_failures: number
  parse_failures: number
  cache_hits: number
  evidence_mode: string
}

export interface ScoreBreakdown {
  authentication: number
  authorization: number
  input_validation: number
  data_exposure: number
  dependency_risk: number | null
  basis: Record<string, string>
}

export interface Suggestion { why: string; fix: string; files: string[]; code_snippet: string | null; severity: Severity; effort: string; provenance: string }
export interface Issue { component: string; issue: string; severity: Severity; rationale: string; affected_entry_points: string[]; provenance: string }

export interface AnalysisResult {
  schema_version: number
  session_id: string
  repo_url: string
  ref: string | null
  commit_sha: string | null
  default_branch: string | null
  demo: boolean
  score: number
  score_breakdown: ScoreBreakdown
  privilege_issues: Issue[]
  suggestions: Suggestion[]
  source_evidence: Evidence[]
  attack_paths: ReviewPath[]
  coverage: Coverage
  files: RepoFile[]
  graph: { nodes: GraphNode[]; edges: GraphEdge[]; cycles: string[][]; layers: number; is_dag: boolean }
  modules: ModuleOutline[]
  limitations: string[]
  diagnostics: Diagnostics
  created_at: string
}

export interface Diagnostics {
  stages_ms?: Record<string, number>
  engine_ms?: Record<string, number>
  parsers?: Record<string, { files: number; failures: number; cached: number; parse_ms: number; lines: number }>
  graph?: { nodes: number; edges: number; components: number; cyclic_components: number; layers: number; largest_cycle: number }
  requests?: { total: number; retries: number; rate_limit_remaining: number | null }
  selection?: Record<string, unknown>
  external_packages?: string[]
  parse_ms_uncached?: number
  bob?: { ok: boolean; mode: string; error: string | null }
}

export interface ScanStats {
  files_total: number
  files_selected: number
  files_inspected: number
  cache_hits: number
  parse_failures: number
  fetch_failures: number
  requests: number
  retries: number
  rate_limit_remaining: number | null
  elapsed_ms: number
}

export interface LogLine { timestamp: string; level: 'debug' | 'info' | 'warn' | 'error'; message: string }

export interface Progress {
  session_id: string
  repo_url: string
  status: ScanStatus
  progress: number
  stage: string
  log_lines: LogLine[]
  error: string | null
  stats: ScanStats
  demo: boolean
}

export interface ScanRow {
  id: string
  repo_url: string
  ref: string | null
  commit_sha: string | null
  status: ScanStatus
  demo: boolean
  created_at: string
  finished_at: string | null
  score: number | null
  error: string | null
}

export interface Impact {
  path: string
  in_graph: boolean
  inspected: boolean
  role: string | null
  direct_dependencies: { path: string; kinds: string[] }[]
  direct_dependents: { path: string; kinds: string[] }[]
  transitive_dependencies: number
  transitive_dependents: { total: number; max_depth: number; items: { path: string; depth: number }[]; truncated: boolean }
  cycle_group: string[]
  affected_components: Record<string, number>
  coverage: { dependents_inspected: number; dependents_total: number; graph_nodes: number; uninspected_source_files: number }
  limitations: string[]
}

export interface SearchHit { kind: 'file' | 'symbol' | 'route' | 'evidence'; path: string; line: number | null; title: string; detail: string; category: string | null; score: number }
export interface SearchResponse { query: string; total: number; items: SearchHit[]; truncated: boolean }

export interface Comparison {
  base: { session_id: string; commit_sha: string | null; created_at: string; score: number }
  head: { session_id: string; commit_sha: string | null; created_at: string; score: number }
  score_delta: number
  files: Record<'added' | 'removed' | 'modified', { total: number; items: string[]; truncated: boolean }>
  evidence: Record<'new' | 'newly_observed' | 'no_longer_observed' | 'removed_with_file' | 'unverified' | 'unchanged' | 'resolved', { total: number; items: (Evidence & { previously_inspected?: boolean; file_in_base?: boolean })[]; truncated: boolean }>
  edges: Record<'added' | 'removed', { total: number; items: { source: string; target: string }[]; truncated: boolean }>
  cycles: { introduced: string[][]; resolved: string[][] }
  notes: string[]
}

export interface PublicConfig {
  demo_mode: boolean
  bob_mode: string
  github_token_configured: boolean
  source_budget: { max_files: number; max_bytes: number; max_file_bytes: number }
  version: string
  parse_cache: { rows: number; bytes: number }
}
