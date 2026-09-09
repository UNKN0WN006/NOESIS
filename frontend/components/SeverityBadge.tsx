import React from 'react'

const tones: Record<string, string> = {
  critical: 'border-rose-300/20 bg-rose-300/[0.07] text-rose-300',
  high: 'border-orange-300/20 bg-orange-300/[0.07] text-orange-300',
  medium: 'border-amber-300/20 bg-amber-300/[0.07] text-amber-300',
  low: 'border-emerald-300/20 bg-emerald-300/[0.07] text-emerald-300',
  unknown: 'border-white/10 bg-white/[0.04] text-slate-400',
}

export function SeverityBadge({ level }: { level?: string | null }) {
  const value = (level || 'unknown').toLowerCase()
  return (
    <span className={`inline-flex rounded-full border px-3 py-1.5 font-mono text-[10px] font-semibold uppercase tracking-[0.16em] ${tones[value] || tones.unknown}`}>
      {value}
    </span>
  )
}
