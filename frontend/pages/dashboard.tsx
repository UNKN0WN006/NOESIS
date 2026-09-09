import React, { useEffect, useMemo, useState } from 'react'
import { useRouter } from 'next/router'
import { FileInspector } from '../components/FileInspector'
import { Heatmap } from '../components/Heatmap'
import { RefactorSuggestion } from '../components/RefactorSuggestion'
import { RepositoryTreemap } from '../components/RepositoryTreemap'
import { RiskList } from '../components/RiskList'
import { ScoreCard } from '../components/ScoreCard'
import { SourceIntelligence } from '../components/SourceIntelligence'
import { SystemTopology } from '../components/SystemTopology'
import type { AnalysisResult } from '../lib/types'

function readStoredResult() {
  const raw = sessionStorage.getItem('noesis_result')
  if (!raw) return null
  try { return JSON.parse(raw) as AnalysisResult } catch { return null }
}

function countCritical(result: AnalysisResult) {
  return result.file_risks.filter((file) => file.severity === 'critical').length + result.privilege_issues.filter((issue) => issue.severity === 'critical').length
}

export default function Dashboard() {
  const router = useRouter()
  const [result, setResult] = useState<AnalysisResult | null>(null)
  const [demo, setDemo] = useState(false)

  useEffect(() => {
    const stored = readStoredResult()
    if (!stored) { router.replace('/'); return }
    setResult(stored)
    setDemo(sessionStorage.getItem('noesis_demo') === 'true')
  }, [router])

  const repoName = useMemo(() => {
    if (!result) return ''
    return result.repo_url.split('/').filter(Boolean).slice(-2).join('/')
  }, [result])

  if (!result) return null
  const critical = countCritical(result)
  const unvalidated = result.data_flows.filter((flow) => !flow.validation).length
  const bytesIndexed = result.coverage?.bytes_indexed || result.file_metrics?.reduce((sum, f) => sum + f.size_bytes, 0) || 0

  return (
    <main className="report-page">
      <div className="report-frame">
        <header className="command-bar">
          <div className="brand-lockup"><div className="noesis-mark">N∴</div><div><div className="brand-line">NOESIS <span>{demo ? 'DEMO' : 'LIVE REPORT'}</span></div><div className="repo-line">{repoName}</div></div></div>
          <div className="command-right"><span>SID {result.session_id.slice(0, 8)}</span><button onClick={() => router.push('/')}>NEW SCAN</button></div>
        </header>

        <nav className="report-jumpbar" aria-label="Report sections">
          <a href="#overview">Overview</a><a href="#topology">Topology</a><a href="#evidence">Evidence</a><a href="#mass">File mass</a><a href="#remediation">Remediation</a><a href="#files">File index</a>
        </nav>

        <section id="overview" className="report-masthead report-anchor">
          <div><div className="eyebrow">Exploitability & structure intelligence</div><h1>System exposure report</h1><p>Repository structure, file mass, inferred trust boundaries and risk propagation presented as one inspectable system.</p></div>
          <div className="masthead-stamp"><span>evidence mode</span><strong>{result.coverage?.evidence_mode || 'repository structure'}</strong><small>{result.coverage?.tree_truncated ? 'PARTIAL TREE' : result.coverage?.source_fetch_failures ? `${result.coverage.source_fetch_failures} SOURCE FETCH MISS` : 'TREE + SOURCE READY'}</small></div>
        </section>

        <nav className="report-index" aria-label="Report sections">
          <a href="#topology"><span>01</span>Topology</a>
          <a href="#evidence"><span>02</span>Evidence</a>
          <a href="#files"><span>03</span>Files & boundaries</a>
          <a href="#remediation"><span>04</span>Remediation</a>
        </nav>

        <div className="summary-band">
          <ScoreCard score={result.score} />
          <div className="summary-ledger">
            <Metric label="Source files" value={result.coverage?.source_files_indexed ?? result.file_metrics?.length ?? 0} />
            <Metric label="Indexed mass" value={formatBytes(bytesIndexed)} />
            <Metric label="Critical signals" value={critical} danger />
            <Metric label="Unvalidated paths" value={unvalidated} danger={unvalidated > 0} />
            <Metric label="Graph nodes" value={result.coverage?.graph_nodes ?? result.topology_nodes?.length ?? 0} />
            <Metric label="Relations" value={result.coverage?.graph_edges ?? result.topology_edges?.length ?? 0} />
            <Metric label="Source inspected" value={`${result.coverage?.source_files_analyzed ?? 0}/${result.coverage?.source_files_indexed ?? 0}`} />
            <Metric label="Evidence lines" value={result.coverage?.evidence_signals ?? 0} danger={(result.source_evidence || []).some((item) => item.severity === 'critical')} />
            <Metric label="Resolved paths" value={result.attack_paths?.length ?? 0} />
          </div>
          <Heatmap breakdown={result.score_breakdown} />
        </div>

        <div id="topology"><div id="topology" className="report-anchor"><SystemTopology nodes={result.topology_nodes || []} edges={result.topology_edges || []} /></div></div>
        <div id="evidence"><div id="evidence" className="report-anchor"><SourceIntelligence evidence={result.source_evidence || []} attackPaths={result.attack_paths || []} /></div></div>
        <div id="files" className="report-split"><RepositoryTreemap files={result.file_metrics || []} /><RiskList entryPoints={result.entry_points} dataFlows={result.data_flows} privilegeIssues={result.privilege_issues} /></div>

        <section id="remediation" className="remediation-section">
          <div className="panel-head"><div><div className="eyebrow">Remediation queue</div><h2>Recommended interventions</h2></div><div className="panel-meta">{result.suggestions.length} actions</div></div>
          <div className="remediation-list">{result.suggestions.map((suggestion, index) => <RefactorSuggestion key={`${suggestion.why}-${index}`} suggestion={suggestion} index={index} />)}</div>
        </section>

        <div id="files" className="report-anchor"><FileInspector files={result.file_risks} /></div>
        <footer className="report-footer"><span>NOESIS / source-assisted structural intelligence</span><span>{new Date(result.created_at).toLocaleString()}</span></footer>
      </div>
    </main>
  )
}

function Metric({ label, value, danger = false }: { label: string; value: string | number; danger?: boolean }) { return <div className={`ledger-cell ${danger ? 'ledger-danger' : ''}`}><span>{label}</span><strong>{value}</strong></div> }
function formatBytes(value: number) { if (value < 1024) return `${value} B`; if (value < 1048576) return `${(value / 1024).toFixed(1)} KB`; return `${(value / 1048576).toFixed(1)} MB` }
