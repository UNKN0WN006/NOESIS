import { ApiError, api, isAbort } from './api/client.js'
import type { AnalysisResult, Comparison, Impact, LogLine, Progress, PublicConfig, ScanRow, ScanStats, SearchResponse } from './api/types.js'
import { Store } from './core/store.js'
import { buildTree, type DirNode } from './lib/tree.js'

export type CenterTab = 'graph' | 'treemap' | 'evidence' | 'paths' | 'impact' | 'outline' | 'compare'
export type LeftTab = 'files' | 'search' | 'history'
export type RequestState = 'idle' | 'starting' | 'polling' | 'loading-result' | 'error'

export interface ScanState {
  id: string | null
  repoUrl: string
  request: RequestState
  status: Progress['status'] | null
  progress: number
  stage: string
  logs: LogLine[]
  stats: ScanStats | null
  error: string | null
}

export interface State {
  config: PublicConfig | null
  backendError: string | null
  scan: ScanState
  result: AnalysisResult | null
  tree: DirNode | null
  history: ScanRow[]
  selected: string | null
  center: CenterTab
  left: LeftTab
  expanded: ReadonlySet<string>
  impact: { path: string | null; data: Impact | null; loading: boolean; error: string | null }
  search: { query: string; data: SearchResponse | null; loading: boolean; error: string | null }
  compare: { baseId: string | null; data: Comparison | null; loading: boolean; error: string | null }
  overlay: null | 'palette' | 'oracle' | 'about' | 'note42'
  activityOpen: boolean
  panes: { left: boolean; right: boolean }
}

const emptyScan: ScanState = { id: null, repoUrl: '', request: 'idle', status: null, progress: 0, stage: '', logs: [], stats: null, error: null }

export const store = new Store<State>({
  config: null,
  backendError: null,
  scan: emptyScan,
  result: null,
  tree: null,
  history: [],
  selected: null,
  center: 'graph',
  left: 'files',
  expanded: new Set(),
  impact: { path: null, data: null, loading: false, error: null },
  search: { query: '', data: null, loading: false, error: null },
  compare: { baseId: null, data: null, loading: false, error: null },
  overlay: null,
  activityOpen: false,
  panes: { left: true, right: true },
})

const POLL_MS = 700

/** Owns every in-flight request for the current scan. Replacing it aborts
 *  the previous poll loop and its pending fetch. */
class ScanSession {
  private controller = new AbortController()
  private timer: number | undefined

  constructor(readonly id: string) {}

  get signal(): AbortSignal {
    return this.controller.signal
  }

  stop(): void {
    window.clearTimeout(this.timer)
    this.controller.abort()
  }

  schedule(fn: () => void): void {
    window.clearTimeout(this.timer)
    this.timer = window.setTimeout(fn, POLL_MS)
  }
}

let session: ScanSession | null = null
let impactController: AbortController | null = null
let searchController: AbortController | null = null
let searchTimer: number | undefined

function setScan(patch: Partial<ScanState>): void {
  store.set((s) => ({ scan: { ...s.scan, ...patch } }))
}

function message(error: unknown): string {
  return error instanceof Error ? error.message : String(error)
}

export async function loadConfig(): Promise<void> {
  try {
    store.set({ config: await api.config(), backendError: null })
  } catch (error) {
    store.set({ backendError: message(error) })
  }
}

export async function refreshHistory(): Promise<void> {
  try {
    const { items } = await api.scans(null)
    store.set({ history: items })
  } catch {
    // History is secondary; the status bar already reports backend errors.
  }
}

export async function startScan(repoUrl: string, ref: string | null): Promise<void> {
  const current = store.get().scan
  if (current.request === 'starting' || current.status === 'queued' || current.status === 'running') return
  session?.stop()
  setScan({ ...emptyScan, repoUrl, request: 'starting', stage: 'Submitting' })
  try {
    const created = await api.start(repoUrl, ref)
    session = new ScanSession(created.session_id)
    setScan({ id: created.session_id, request: 'polling', status: 'queued', stage: 'Queued' })
    location.hash = `#/scan/${created.session_id}`
    poll(session)
    void refreshHistory()
  } catch (error) {
    setScan({ request: 'error', error: message(error) })
  }
}

async function poll(current: ScanSession): Promise<void> {
  try {
    const progress = await api.progress(current.id, current.signal)
    if (session !== current) return
    setScan({ status: progress.status, progress: progress.progress, stage: progress.stage, logs: progress.log_lines, stats: progress.stats, repoUrl: progress.repo_url, error: progress.error })
    if (progress.status === 'completed') {
      await loadResult(current)
    } else if (progress.status === 'failed' || progress.status === 'cancelled') {
      setScan({ request: 'idle' })
      void refreshHistory()
    } else {
      current.schedule(() => void poll(current))
    }
  } catch (error) {
    if (isAbort(error) || session !== current) return
    setScan({ request: 'error', error: message(error) })
  }
}

async function loadResult(current: ScanSession): Promise<void> {
  setScan({ request: 'loading-result', stage: 'Loading report' })
  const result = await api.result(current.id, current.signal)
  if (session !== current) return
  applyResult(result)
  setScan({ request: 'idle' })
  void refreshHistory()
}

function applyResult(result: AnalysisResult): void {
  impactController?.abort()
  searchController?.abort()
  window.clearTimeout(searchTimer)
  const top = new Set(buildTree(result.files).children.filter((c) => c.kind === 'dir').map((c) => c.path))
  store.set({
    result,
    tree: buildTree(result.files),
    selected: null,
    expanded: top,
    impact: { path: null, data: null, loading: false, error: null },
    search: { query: '', data: null, loading: false, error: null },
    compare: { baseId: null, data: null, loading: false, error: null },
  })
}

/** Open an existing scan by id (history, reload, shared link). */
export async function openScan(id: string): Promise<void> {
  const current = store.get()
  if (current.scan.id === id && (current.result?.session_id === id || current.scan.request !== 'idle')) return
  session?.stop()
  session = new ScanSession(id)
  setScan({ ...emptyScan, id, request: 'polling', stage: 'Opening scan' })
  void poll(session)
}

export async function cancelScan(): Promise<void> {
  const id = store.get().scan.id
  if (!id || !['queued', 'running'].includes(store.get().scan.status ?? '')) return
  try {
    await api.cancel(id)
    if (store.get().scan.id === id && ['queued', 'running'].includes(store.get().scan.status ?? '')) setScan({ stage: 'Cancelling' })
  } catch (error) {
    if (store.get().scan.id === id) setScan({ error: message(error) })
  }
}

export function select(path: string | null, options: { center?: CenterTab } = {}): void {
  if (path === store.get().selected && !options.center) return
  const expanded = new Set(store.get().expanded)
  if (path) {
    const parts = path.split('/')
    for (let i = 1; i < parts.length; i++) expanded.add(parts.slice(0, i).join('/'))
  }
  store.set({ selected: path, expanded, ...(options.center ? { center: options.center } : {}) })
  if (store.get().center === 'impact') void loadImpact()
}

export async function loadImpact(): Promise<void> {
  const { result, selected } = store.get()
  if (!result || !selected) return
  if (store.get().impact.path === selected && (store.get().impact.data || store.get().impact.loading)) return
  impactController?.abort()
  const controller = new AbortController()
  impactController = controller
  const isCurrent = () => impactController === controller && store.get().result?.session_id === result.session_id && store.get().selected === selected
  store.set({ impact: { path: selected, data: null, loading: true, error: null } })
  try {
    const data = await api.impact(result.session_id, selected, controller.signal)
    if (!isCurrent()) return
    store.set({ impact: { path: selected, data, loading: false, error: null } })
  } catch (error) {
    if (isAbort(error) || !isCurrent()) return
    store.set({ impact: { path: selected, data: null, loading: false, error: message(error) } })
  }
}

export function search(query: string): void {
  window.clearTimeout(searchTimer)
  searchController?.abort()
  store.set((s) => ({ search: { ...s.search, query, loading: Boolean(query.trim()), error: null, data: query.trim() ? s.search.data : null } }))
  const result = store.get().result
  if (!result || !query.trim()) return
  searchTimer = window.setTimeout(async () => {
    searchController = new AbortController()
    try {
      const data = await api.search(result.session_id, query, searchController.signal)
      if (store.get().search.query === query && store.get().result?.session_id === result.session_id) store.set({ search: { query, data, loading: false, error: null } })
    } catch (error) {
      if (!isAbort(error) && store.get().search.query === query && store.get().result?.session_id === result.session_id) store.set({ search: { query, data: null, loading: false, error: message(error) } })
    }
  }, 140)
}

export async function compareWith(baseId: string): Promise<void> {
  const result = store.get().result
  if (!result) return
  store.set({ center: 'compare', compare: { baseId, data: null, loading: true, error: null } })
  try {
    const data = await api.compare(baseId, result.session_id)
    if (store.get().result?.session_id !== result.session_id || store.get().compare.baseId !== baseId) return
    store.set({ compare: { baseId, data, loading: false, error: null } })
  } catch (error) {
    if (store.get().result?.session_id !== result.session_id || store.get().compare.baseId !== baseId) return
    store.set({ compare: { baseId, data: null, loading: false, error: error instanceof ApiError ? error.message : message(error) } })
  }
}

export function setCenter(center: CenterTab): void {
  store.set({ center })
  if (center === 'impact') void loadImpact()
}

export function toggleExpanded(path: string): void {
  const expanded = new Set(store.get().expanded)
  if (expanded.has(path)) expanded.delete(path)
  else expanded.add(path)
  store.set({ expanded })
}

export function routeFromHash(): void {
  const match = /^#\/scan\/([0-9a-f-]{8,64})/.exec(location.hash)
  if (match) void openScan(match[1])
}
