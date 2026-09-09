import React from 'react'
import { SeverityBadge } from './SeverityBadge'
import type { ArchitectureNode } from '../lib/types'

export function ArchitectureMap({ nodes = [] }: { nodes?: ArchitectureNode[] }) {
  return (
    <section className="glass rounded-[26px] p-6">
      <div className="mb-5 flex items-center justify-between gap-4">
        <div>
          <div className="eyebrow">Architecture map</div>
          <p className="mt-2 text-xs text-slate-500">Repository roles inferred from structure and source signals.</p>
        </div>
        <span className="font-mono text-[10px] text-slate-600">{nodes.length} nodes</span>
      </div>

      <div className="grid gap-3 md:grid-cols-2 xl:grid-cols-3">
        {nodes.map((node, index) => (
          <article key={`${node.name}-${index}`} className="glass-soft rounded-2xl p-4">
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="font-mono text-[9px] text-emerald-200/[0.55]">NODE {String(index + 1).padStart(2, '0')}</div>
                <h3 className="mt-1 text-sm font-semibold capitalize text-slate-100">{node.name}</h3>
                <p className="mt-1 text-xs leading-5 text-slate-500">{node.desc}</p>
              </div>
              <SeverityBadge level={node.risk_level} />
            </div>

            <div className="mt-4 border-t border-white/[0.06] pt-3">
              <div className="eyebrow mb-2">Observed files</div>
              <div className="space-y-1.5">
                {node.files.slice(0, 5).map((file) => (
                  <div key={file} className="truncate font-mono text-[10px] text-slate-400">{file}</div>
                ))}
                {node.files.length > 5 && <div className="font-mono text-[9px] text-slate-600">+{node.files.length - 5} more</div>}
              </div>
            </div>
          </article>
        ))}
      </div>
    </section>
  )
}
