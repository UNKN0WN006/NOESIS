import React, { useMemo, useState } from 'react'
import type { FileMetric, Severity } from '../lib/types'

function severityClass(level: Severity) { return `treemap-${level}` }
function bytes(value: number) { if (value < 1024) return `${value} B`; if (value < 1048576) return `${(value / 1024).toFixed(1)} KB`; return `${(value / 1048576).toFixed(1)} MB` }

export function RepositoryTreemap({ files = [] }: { files?: FileMetric[] }) {
  const visible = useMemo(() => [...files].sort((a, b) => b.size_bytes - a.size_bytes).slice(0, 34), [files])
  const total = visible.reduce((sum, file) => sum + Math.max(file.size_bytes, 1), 0)
  const [selected, setSelected] = useState<FileMetric | null>(visible[0] || null)

  return (
    <section className="instrument">
      <div className="panel-head">
        <div><div className="eyebrow">Repository mass / real bytes</div><h2>File weight map</h2></div>
        <div className="panel-meta">top {visible.length} source files</div>
      </div>
      <div className="mass-grid">
        <div className="treemap" aria-label="File-size treemap">
          {visible.map((file) => {
            const share = total ? file.size_bytes / total : 0
            const basis = Math.max(7.5, Math.min(34, share * 100 * 2.2))
            return (
              <button key={file.path} type="button" onClick={() => setSelected(file)} className={`treemap-cell ${severityClass(file.severity)} ${selected?.path === file.path ? 'is-selected' : ''}`} style={{ flexBasis: `${basis}%`, flexGrow: Math.max(1, file.size_bytes) }} title={file.path}>
                <span className="treemap-name">{file.path.split('/').pop() || file.path}</span>
                <span className="treemap-size">{bytes(file.size_bytes)}{file.source_analyzed ? ' · inspected' : ''}</span>
                {file.risk_score >= 60 && <b>{file.risk_score}</b>}
              </button>
            )
          })}
          {visible.length === 0 && <div className="empty-instrument">No source-file metrics available.</div>}
        </div>
        <aside className="mass-inspector">
          {selected && <>
            <div className="eyebrow">Selected file</div>
            <h3>{selected.path}</h3>
            <dl><div><dt>Exact bytes</dt><dd>{selected.size_bytes.toLocaleString()}</dd></div><div><dt>Source LOC</dt><dd>{selected.exact_loc != null ? selected.exact_loc.toLocaleString() : `~${selected.estimated_loc.toLocaleString()}`}</dd></div><div><dt>Source pass</dt><dd>{selected.source_analyzed ? 'inspected' : 'metadata only'}</dd></div><div><dt>Local imports</dt><dd>{selected.import_count}</dd></div><div><dt>Evidence</dt><dd>{selected.evidence_count}</dd></div><div><dt>Component</dt><dd>{selected.component}</dd></div><div><dt>Risk</dt><dd>{selected.risk_score}/100</dd></div></dl>
            <p>Rectangle area follows exact GitHub file size. LOC is exact only for files fetched by the source pass; otherwise it remains a byte-based estimate.</p>
          </>}
        </aside>
      </div>
    </section>
  )
}
