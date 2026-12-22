import { api } from '../api/client.js'
import type { AnalysisResult } from '../api/types.js'
import { h, replace } from '../core/dom.js'
import { tuple } from '../core/store.js'
import { band, bytes, repoName, shortSha, timestamp } from '../lib/format.js'
import { select, setCenter, store } from '../state.js'
import { header, mark, pathLink, scoreCell } from './common.js'

const FACTORS: [keyof AnalysisResult['score_breakdown'], string][] = [
  ['authentication', 'Authentication'],
  ['authorization', 'Authorisation'],
  ['input_validation', 'Input validation'],
  ['data_exposure', 'Data exposure'],
  ['dependency_risk', 'Package dependencies'],
]

const open = (path: string) => select(path)

function noteKey(result: AnalysisResult, path: string): string {
  return `noesis:note:${result.repo_url}:${path}`
}

function readNote(key: string): string {
  try {
    return localStorage.getItem(key) ?? ''
  } catch {
    return ''
  }
}

function writeNote(key: string, value: string): boolean {
  try {
    if (value) localStorage.setItem(key, value)
    else localStorage.removeItem(key)
    return true
  } catch {
    return false
  }
}

function summary(result: AnalysisResult): Node[] {
  const c = result.coverage
  return [
    h('section', null,
      h('h3', { class: 'repo-title' }, repoName(result.repo_url)),
      h('dl', { class: 'kv' },
        h('dt', null, 'Ref'), h('dd', { class: 'mono' }, result.ref ?? '—'),
        h('dt', null, 'Commit'), h('dd', { class: 'mono' }, shortSha(result.commit_sha)),
        h('dt', null, 'Scanned'), h('dd', { class: 'mono' }, timestamp(result.created_at)),
        h('dt', null, 'Inspected'), h('dd', { class: 'num' }, `${c.source_files_analyzed} of ${c.source_files_indexed} source files`),
        h('dt', null, 'Lines parsed'), h('dd', { class: 'num' }, c.source_lines_analyzed.toLocaleString('en-US')),
        h('dt', null, 'Graph'), h('dd', { class: 'num' }, `${c.graph_nodes} modules, ${c.graph_edges} edges, ${result.graph.cycles.length} cycles`))),
    h('section', null, header('Review priority', scoreCell(result.score)),
      h('p', { class: 'muted small' }, 'Ranks where to look first. It is not an exploitability or likelihood estimate.'),
      h('dl', { class: 'factors' }, FACTORS.map(([key, label]) => {
        const value = result.score_breakdown[key] as number | null
        return [
          h('dt', null, label, h('span', { class: 'num factor-value' }, value === null ? 'not assessed' : String(value))),
          h('dd', { class: 'muted small' }, result.score_breakdown.basis[key] ?? ''),
        ]
      }))),
    result.privilege_issues.length ? h('section', null, header('Findings'), h('ul', { class: 'plain findings' }, result.privilege_issues.map((issue) =>
      h('li', null, h('div', null, mark(issue.severity), ' ', issue.issue, issue.provenance === 'bob' ? h('span', { class: 'muted' }, ' (IBM Bob)') : null),
        h('p', { class: 'muted small' }, issue.rationale))))) : null,
    h('section', { class: 'limits' }, header('Analysis limitations'), h('ul', null, result.limitations.map((l) => h('li', null, l)))),
  ].filter(Boolean) as Node[]
}

// Token colouring is presentation only. All source is inserted as text nodes.
function sourcePanel(result: AnalysisResult, path: string, evidenceLines: number[]): HTMLElement {
  const body = h('div', { class: 'source-body' })
  let request = 0
  const load = async (line: number) => {
    const current = ++request
    replace(body, h('p', { class: 'muted' }, 'Retrieving pinned blob…'))
    try {
      const source = await api.source(result.session_id, path, line)
      if (current !== request || !body.isConnected) return
      const seen = new Set(evidenceLines)
      const rows = source.lines.map((text, index) => {
        const n = source.start + index
        const parts = text.split(/(#[^\n]*|\/\/[^\n]*|"[^"\n]*"|'[^'\n]*'|\b(?:def|class|return|from|import|const|let|function|export|async|await|if|else|for|while|new|true|false|None|null)\b)/g)
        return h('div', { class: `source-line${seen.has(n) ? ' has-evidence' : ''}${n === line ? ' source-focus' : ''}` },
          h('span', { class: 'source-number' }, n), h('code', null, parts.map((part, i) => i % 2 ? h('span', { class: 'source-token' }, part) : part)))
      })
      replace(body, h('p', { class: 'muted small' }, `${source.total_lines} lines · pinned SHA ${source.sha.slice(0, 10)} · best-effort redaction`),
        h('div', { class: 'source-scroll', tabindex: '0' }, rows),
        h('div', { class: 'button-row' }, h('button', { class: 'button button-quiet', disabled: source.start === 1, onclick: () => void load(Math.max(1, source.start - 90)) }, 'Previous'),
          h('button', { class: 'button button-quiet', disabled: source.start + source.lines.length > source.total_lines, onclick: () => void load(source.start + source.lines.length + 29) }, 'Next')))
      body.querySelector('.source-focus')?.scrollIntoView({ block: 'nearest' })
    } catch (error) {
      if (current === request) replace(body, h('p', { role: 'alert' }, error instanceof Error ? error.message : 'Source unavailable.'))
    }
  }
  return h('section', null, header('Source context'), h('p', { class: 'muted small' }, 'Fetch on request. Redaction is best effort.'),
    h('div', { class: 'button-row' }, h('button', { class: 'button button-quiet', onclick: () => void load(evidenceLines[0] ?? 1) }, 'Inspect source'),
      ...Array.from(new Set(evidenceLines)).slice(0, 10).map((line) => h('button', { class: 'button button-quiet mono', onclick: () => void load(line) }, `L${line}`))), body)
}

function fileDetails(result: AnalysisResult, path: string): Node[] {
  const file = result.files.find((f) => f.path === path)
  const node = result.graph.nodes.find((n) => n.id === path)
  const module = result.modules.find((m) => m.path === path)
  const evidence = result.source_evidence.filter((e) => e.path === path)
  const importers = result.graph.edges.filter((e) => e.target === path).map((e) => e.source)
  const imports = result.graph.edges.filter((e) => e.source === path).map((e) => e.target)
  const key = noteKey(result, path)
  const status = h('span', { class: 'muted small' })
  const notes = h('textarea', {
    class: 'field notes', rows: '4', placeholder: 'Notes for this file, kept in this browser only', 'aria-label': `Review notes for ${path}`,
    oninput: (e: Event) => { status.textContent = writeNote(key, (e.target as HTMLTextAreaElement).value) ? 'Saved locally' : 'Browser storage unavailable; notes will not persist' },
  })
  notes.value = readNote(key)
  return [
    h('section', null,
      h('h3', { class: 'mono file-title' }, path),
      h('dl', { class: 'kv' },
        h('dt', null, 'Language'), h('dd', null, file?.language ?? 'not source'),
        h('dt', null, 'Component'), h('dd', null, file?.role ?? '—'),
        h('dt', null, 'Size'), h('dd', { class: 'num' }, file ? (file.size < 1024 ? bytes(file.size) : `${bytes(file.size)} (${file.size.toLocaleString('en-US')} B)`) : '—'),
        h('dt', null, 'Blob'), h('dd', { class: 'mono' }, shortSha(file?.sha)),
        h('dt', null, 'Source'), h('dd', null, module ? `inspected with ${module.parser}${module.parse_ok ? '' : ' (fallback)'}` : 'metadata only'),
        h('dt', null, 'Review priority'), h('dd', null, file?.source ? h('span', { class: `score score-${band(file.risk)} num` }, String(file.risk)) : '—'),
        node ? [h('dt', null, 'Dependents'), h('dd', { class: 'num' }, `${node.dependents} transitive, ${node.in_degree} direct`)] : null,
        node && node.scc >= 0 ? [h('dt', null, 'Cycle'), h('dd', null, `group ${node.scc + 1}`)] : null),
      h('div', { class: 'button-row' },
        h('button', { class: 'button button-quiet', type: 'button', onclick: () => setCenter('impact') }, 'Dependency impact'),
        h('button', { class: 'button button-quiet', type: 'button', onclick: () => setCenter('outline') }, 'Outline'))),
    h('section', null, header('Evidence', h('span', { class: 'num muted' }, String(evidence.length))),
      evidence.length ? h('ul', { class: 'plain evidence-list' }, evidence.map((e) => h('li', null,
        h('div', null, mark(e.severity), h('span', { class: 'num muted' }, ` ${e.line} `), e.title),
        h('div', { class: 'muted small' }, `${e.category}, ${e.method}, ${e.confidence} confidence`))))
        : h('p', { class: 'muted small' }, module ? 'No matching evidence in this file.' : 'Not inspected, so no evidence was collected.')),
    file?.inspected ? sourcePanel(result, path, evidence.map((e) => e.line)) : h('section', null, header('Source context'), h('p', { class: 'muted small' }, 'Preview is limited to inspected files.')),
    h('section', null, header('Imports', h('span', { class: 'num muted' }, String(imports.length))),
      imports.length ? h('ul', { class: 'plain rel-list' }, imports.map((p) => h('li', null, pathLink(p, open)))) : h('p', { class: 'muted small' }, module ? 'No imports resolved to repository files.' : 'Unknown: not inspected.')),
    h('section', null, header('Imported by', h('span', { class: 'num muted' }, String(importers.length))),
      importers.length ? h('ul', { class: 'plain rel-list' }, importers.map((p) => h('li', null, pathLink(p, open)))) : h('p', { class: 'muted small' }, 'No inspected file imports it.')),
    h('section', null, header('Review notes'), notes, status),
  ]
}

export function inspector(): HTMLElement {
  const body = h('div', { class: 'inspector-body' })
  const root = h('aside', { class: 'pane pane-right', 'aria-label': 'Inspector' },
    h('div', { class: 'pane-title' }, h('h2', null, 'Inspector'), h('button', { class: 'link small', type: 'button', onclick: () => select(null) }, 'Scan summary')), body)
  store.watch(tuple((s) => s.result, (s) => s.selected), ([result, selected]) => {
    if (!result) return replace(body, h('p', { class: 'muted small pad' }, 'Details of the selected file or of the open scan appear here.'))
    replace(body, ...(selected ? fileDetails(result, selected) : summary(result)))
    body.scrollTop = 0
  })
  return root
}

