import React, { useMemo, useState } from 'react'
import { SeverityBadge } from './SeverityBadge'
import type { FileRisk } from '../lib/types'

export function FileInspector({ files = [] }: { files?: FileRisk[] }) {
  const [ascending, setAscending] = useState(false)
  const sorted = useMemo(
    () => [...files].sort((a, b) => ascending ? a.risk_score - b.risk_score : b.risk_score - a.risk_score),
    [files, ascending]
  )

  return (
    <section className="glass rounded-[26px] p-7">
      <div className="mb-6 flex items-center justify-between gap-4">
        <div>
          <div className="eyebrow">File risk index</div>
          <p className="mt-3 text-sm text-slate-400">Highest-signal files in the current analysis.</p>
        </div>
        <button className="button-quiet py-2.5" onClick={() => setAscending(!ascending)}>
          {ascending ? 'highest first' : 'lowest first'} ↕
        </button>
      </div>

      <div className="overflow-hidden rounded-2xl border border-white/[0.06]">
        {sorted.map((file) => (
          <div key={file.path} className="grid gap-4 border-b border-white/[0.05] bg-black/10 p-5 last:border-0 md:grid-cols-[64px_1fr_auto] md:items-center">
            <div className="font-mono text-[32px] font-semibold leading-none text-slate-200">{file.risk_score}</div>
            <div className="min-w-0">
              <div className="report-path">{file.path}</div>
              <div className="mt-2 text-sm text-slate-500">{file.issues.join(' · ') || 'No specific issue label'}</div>
            </div>
            <div className="flex items-center gap-3">
              {file.language && <span className="report-meta uppercase">{file.language}</span>}
              <SeverityBadge level={file.severity} />
            </div>
          </div>
        ))}
        {sorted.length === 0 && <div className="empty-note">No file-level risk records are available.</div>}
      </div>
    </section>
  )
}
