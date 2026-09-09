import React, { useEffect, useState } from 'react'
import { useRouter } from 'next/router'
import { LogViewer } from '../components/LogViewer'

type LogLine = {
  timestamp: string
  level: 'info' | 'debug' | 'warn' | 'error'
  message: string
}

type ProgressPayload = {
  status: string
  progress: number
  stage?: string
  log_lines?: LogLine[]
  error?: string | null
}

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

async function readError(response: Response) {
  const text = await response.text()
  try {
    const data = JSON.parse(text)
    return data.error || data.detail || text
  } catch {
    return text || `Request failed with status ${response.status}`
  }
}

export default function LoadingPage() {
  const router = useRouter()
  const [progress, setProgress] = useState(0)
  const [stage, setStage] = useState('Preparing scan')
  const [logs, setLogs] = useState<LogLine[]>([])
  const [error, setError] = useState('')

  useEffect(() => {
    let cancelled = false

    async function run() {
      const repoUrl = sessionStorage.getItem('noesis_repo_url')
      if (!repoUrl) {
        await router.replace('/')
        return
      }

      try {
        const start = await fetch('/api/analysis', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ repo_url: repoUrl }),
        })

        if (!start.ok) throw new Error(await readError(start))
        const session = await start.json()
        const sessionId = session.session_id as string

        while (!cancelled) {
          const response = await fetch(`/api/analysis?session_id=${encodeURIComponent(sessionId)}&action=progress`)
          if (!response.ok) throw new Error(await readError(response))

          const data: ProgressPayload = await response.json()
          setProgress(data.progress || 0)
          setStage(data.stage || 'Analyzing repository')
          setLogs(data.log_lines || [])

          if (data.status === 'failed') {
            throw new Error(data.error || 'The analysis pipeline failed. Check the backend log for the underlying error.')
          }

          if (data.status === 'completed' || data.progress >= 100) break
          await sleep(850)
        }

        if (cancelled) return

        const resultResponse = await fetch(`/api/analysis?session_id=${encodeURIComponent(sessionId)}&action=result`)
        if (!resultResponse.ok) throw new Error(await readError(resultResponse))

        const result = await resultResponse.json()
        sessionStorage.setItem('noesis_result', JSON.stringify(result))
        sessionStorage.setItem('noesis_session_id', sessionId)
        sessionStorage.setItem('noesis_demo', sessionId === 'sample' ? 'true' : 'false')
        await router.push('/dashboard')
      } catch (err) {
        if (!cancelled) setError(err instanceof Error ? err.message : 'Analysis failed')
      }
    }

    run()
    return () => { cancelled = true }
  }, [router])

  if (error) {
    return (
      <main className="grid min-h-screen place-items-center px-5">
        <section className="glass w-full max-w-xl rounded-3xl p-8">
          <div className="eyebrow text-rose-300/80">Analysis interrupted</div>
          <h1 className="mt-3 text-3xl font-semibold text-white">NOESIS could not finish this scan.</h1>
          <p className="mt-4 text-base leading-7 text-slate-400">{error}</p>
          <button onClick={() => router.push('/')} className="button-quiet mt-8">Return to repository input</button>
        </section>
      </main>
    )
  }

  return (
    <main className="min-h-screen px-5 py-8 md:px-8">
      <div className="mx-auto max-w-[1540px]">
        <header className="flex items-center justify-between">
          <div className="brand-lockup">
            <div className="noesis-mark">N∴</div>
            <div>
              <div className="brand-line">NOESIS <span>LIVE SCAN</span></div>
              <div className="repo-line">active analysis</div>
            </div>
          </div>
          <div className="font-mono text-xl text-emerald-200">{String(progress).padStart(2, '0')}%</div>
        </header>

        <section className="grid gap-5 pt-16 lg:grid-cols-[.74fr_1.26fr]">
          <div className="glass rounded-[28px] p-8">
            <div className="eyebrow">Current stage</div>
            <h1 className="mt-3 text-4xl font-semibold tracking-tight text-white">{stage}</h1>
            <p className="mt-5 text-base leading-7 text-slate-400">
              The report is assembled from repository structure, selected source evidence, resolved local imports and cross-component security signals.
            </p>

            <div className="mt-10">
              <div className="mb-3 flex justify-between font-mono text-sm uppercase tracking-[0.16em] text-slate-500">
                <span>pipeline</span><span>{progress}/100</span>
              </div>
              <div className="h-2 overflow-hidden rounded-full bg-white/[0.06]">
                <div className="h-full rounded-full bg-emerald-200 transition-[width] duration-500" style={{ width: `${progress}%` }} />
              </div>
            </div>

            <div className="mt-9 grid grid-cols-3 gap-3">
              {['INGEST', 'SOURCE', 'SCORE'].map((label, index) => {
                const active = progress >= index * 34
                return (
                  <div key={label} className={`rounded-xl border p-4 ${active ? 'border-emerald-200/[0.15] bg-emerald-200/[0.04]' : 'border-white/[0.06] bg-black/10'}`}>
                    <div className={`font-mono text-[11px] tracking-[0.18em] ${active ? 'text-emerald-200/80' : 'text-slate-600'}`}>{label}</div>
                  </div>
                )
              })}
            </div>
          </div>

          <section className="glass rounded-[28px] p-4">
            <div className="flex items-center justify-between px-4 py-3">
              <div className="eyebrow">Execution trace</div>
              <div className="flex gap-1.5">
                <span className="h-2.5 w-2.5 rounded-full bg-white/10" />
                <span className="h-2.5 w-2.5 rounded-full bg-white/10" />
                <span className="h-2.5 w-2.5 rounded-full bg-emerald-200/60" />
              </div>
            </div>
            <LogViewer logs={logs.map((log) => ({ ts: log.timestamp, level: log.level, message: log.message }))} />
          </section>
        </section>
      </div>
    </main>
  )
}
