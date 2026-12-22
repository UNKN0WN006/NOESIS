import type { AnalysisResult, Comparison, Impact, Progress, PublicConfig, ScanRow, SearchResponse } from './types.js'

export class ApiError extends Error {
  constructor(message: string, readonly status: number) {
    super(message)
  }
}

function describe(detail: unknown): string {
  if (typeof detail === 'string') return detail
  if (Array.isArray(detail)) {
    return detail.map((item) => (item && typeof item === 'object' && 'msg' in item ? String((item as { msg: unknown }).msg).replace(/^Value error, /, '') : String(item))).join('; ')
  }
  return 'Request failed'
}

async function request<T>(path: string, init: RequestInit = {}): Promise<T> {
  let response: Response
  try {
    response = await fetch(path, { ...init, headers: { 'Content-Type': 'application/json', ...(init.headers || {}) } })
  } catch (error) {
    if (error instanceof DOMException && error.name === 'AbortError') throw error
    throw new ApiError('The NOESIS backend is not reachable.', 0)
  }
  const text = await response.text()
  let body: unknown = null
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    body = null
  }
  if (!response.ok || response.status === 202) {
    const detail = body && typeof body === 'object' && 'detail' in body ? (body as { detail: unknown }).detail : text
    throw new ApiError(describe(detail) || `HTTP ${response.status}`, response.status)
  }
  return body as T
}

const q = (params: Record<string, string | number>) => new URLSearchParams(Object.entries(params).map(([k, v]) => [k, String(v)])).toString()

export const api = {
  config: (signal?: AbortSignal) => request<PublicConfig>('/api/config', { signal }),
  start: (repoUrl: string, ref: string | null) =>
    request<{ session_id: string; status: string }>('/api/analyze', { method: 'POST', body: JSON.stringify({ repo_url: repoUrl, ref }) }),
  progress: (id: string, signal?: AbortSignal) => request<Progress>(`/api/analyze/${encodeURIComponent(id)}/progress`, { signal }),
  result: (id: string, signal?: AbortSignal) => request<AnalysisResult>(`/api/analyze/${encodeURIComponent(id)}/result`, { signal }),
  cancel: (id: string) => request<{ cancelled: boolean }>(`/api/analyze/${encodeURIComponent(id)}/cancel`, { method: 'POST' }),
  scans: (repoUrl: string | null, signal?: AbortSignal) =>
    request<{ items: ScanRow[] }>(`/api/scans?${q(repoUrl ? { repo_url: repoUrl, limit: 100 } : { limit: 100 })}`, { signal }),
  impact: (id: string, path: string, signal?: AbortSignal) =>
    request<Impact>(`/api/scans/${encodeURIComponent(id)}/impact?${q({ path, limit: 500 })}`, { signal }),
  search: (id: string, query: string, signal?: AbortSignal) =>
    request<SearchResponse>(`/api/scans/${encodeURIComponent(id)}/search?${q({ q: query, limit: 200 })}`, { signal }),
  source: (id: string, path: string, line: number, signal?: AbortSignal) =>
    request<{ path: string; sha: string; start: number; total_lines: number; lines: string[]; redaction: string }>(`/api/scans/${encodeURIComponent(id)}/source?${q({ path, line })}`, { signal }),
  compare: (base: string, head: string, signal?: AbortSignal) => request<Comparison>(`/api/scans/compare?${q({ base, head })}`, { signal }),
}

export function isAbort(error: unknown): boolean {
  return error instanceof DOMException && error.name === 'AbortError'
}
