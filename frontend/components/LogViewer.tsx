import React, { useEffect, useRef } from 'react'

export type LogLine = {
  ts: string
  level: string
  message: string
}

function tone(level: string) {
  if (level === 'error') return 'text-rose-300'
  if (level === 'warn') return 'text-amber-300'
  if (level === 'debug') return 'text-slate-600'
  return 'text-slate-300'
}

export function LogViewer({ logs }: { logs: LogLine[] }) {
  const ref = useRef<HTMLDivElement>(null)

  useEffect(() => {
    ref.current?.scrollTo({ top: ref.current.scrollHeight })
  }, [logs])

  return (
    <div ref={ref} className="h-[480px] overflow-y-auto rounded-[20px] border border-white/[0.06] bg-black/25 p-4 font-mono text-[12px]">
      {logs.length === 0 && <div className="text-slate-600">waiting for pipeline output…</div>}
      {logs.map((log, index) => (
        <div key={`${log.ts}-${index}`} className="grid grid-cols-[70px_54px_1fr] gap-3 border-b border-white/[0.035] py-2.5 last:border-0">
          <span className="text-slate-700">{new Date(log.ts).toISOString().slice(11, 19)}</span>
          <span className={`uppercase ${tone(log.level)}`}>{log.level}</span>
          <span className={tone(log.level)}>{log.message}</span>
        </div>
      ))}
    </div>
  )
}
