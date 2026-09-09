import React from 'react'
import { SeverityBadge } from './SeverityBadge'
import type { Suggestion } from '../lib/types'

export function RefactorSuggestion({ suggestion, index }: { suggestion: Suggestion; index: number }) {
  return (
    <article className="glass rounded-[24px] p-6">
      <div className="flex flex-col gap-6 lg:flex-row lg:items-start">
        <div className="lg:w-[36%]">
          <div className="flex flex-wrap items-center gap-2.5">
            <span className="report-meta text-emerald-200/[0.72]">FIX {String(index + 1).padStart(2, '0')}</span>
            <SeverityBadge level={suggestion.severity} />
            <span className="report-meta uppercase">{suggestion.effort} effort</span>
          </div>
          <h3 className="mt-4 text-lg font-semibold text-slate-100">Why it matters</h3>
          <p className="mt-3 text-sm leading-7 text-slate-400">{suggestion.why}</p>
        </div>

        <div className="border-white/[0.07] lg:w-[64%] lg:border-l lg:pl-6">
          <div className="eyebrow">Recommended change</div>
          <p className="mt-3 text-base leading-7 text-slate-200">{suggestion.fix}</p>

          {suggestion.code_snippet && (
            <pre className="mt-5 overflow-x-auto rounded-xl border border-white/[0.06] bg-black/30 p-4 text-[12px] leading-6 text-emerald-100/80"><code>{suggestion.code_snippet}</code></pre>
          )}

          {suggestion.files?.length > 0 && (
            <div className="mt-5 flex flex-wrap gap-2">
              {suggestion.files.map((file) => <span key={file} className="report-tag">{file}</span>)}
            </div>
          )}
        </div>
      </div>
    </article>
  )
}
