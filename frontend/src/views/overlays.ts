// Command palette, The Oracle (engine diagnostics), About, and the note
// behind palette entry "42".

import { classes, h, replace } from '../core/dom.js'
import { duration, plural } from '../lib/format.js'
import { cancelScan, setCenter, store, type CenterTab } from '../state.js'

interface Command { id: string; label: string; hint?: string; run: () => void; hidden?: boolean }

function commands(): Command[] {
  const tab = (id: CenterTab, label: string, key: string): Command => ({ id: `tab-${id}`, label: `Show ${label}`, hint: key, run: () => setCenter(id) })
  return [
    tab('graph', 'dependency graph', '1'), tab('treemap', 'treemap', '2'), tab('evidence', 'evidence', '3'), tab('paths', 'review paths', '4'),
    tab('impact', 'dependency impact', '5'), tab('outline', 'source outline', '6'), tab('compare', 'scan comparison', '7'),
    { id: 'scan', label: 'New scan', hint: 'n', run: () => document.querySelector<HTMLInputElement>('#repo-url')?.focus() },
    { id: 'cancel', label: 'Cancel running scan', run: () => void cancelScan() },
    { id: 'search', label: 'Search the scan', hint: '/', run: () => store.set({ left: 'search' }) },
    { id: 'history', label: 'Scan history', run: () => store.set({ left: 'history' }) },
    { id: 'activity', label: 'Toggle engine activity log', hint: 'l', run: () => store.set((s) => ({ activityOpen: !s.activityOpen })) },
    { id: 'left', label: 'Toggle repository pane', hint: '[', run: () => store.set((s) => ({ panes: { ...s.panes, left: !s.panes.left } })) },
    { id: 'right', label: 'Toggle inspector pane', hint: ']', run: () => store.set((s) => ({ panes: { ...s.panes, right: !s.panes.right } })) },
    { id: 'oracle', label: 'The Oracle: engine timings and graph invariants', run: () => store.set({ overlay: 'oracle' }) },
    { id: 'about', label: 'About NOESIS', run: () => store.set({ overlay: 'about' }) },
    { id: '42', label: '42', run: () => store.set({ overlay: 'note42' }), hidden: true },
  ]
}

function dialog(title: string, ...content: (Node | null)[]): HTMLElement {
  const close = () => store.set({ overlay: null })
  const panel = h('div', { class: 'dialog', role: 'dialog', 'aria-modal': 'true', 'aria-label': title },
    h('div', { class: 'dialog-head' }, h('h2', null, title), h('button', { class: 'link', type: 'button', onclick: close, 'aria-label': 'Close' }, 'Close')),
    h('div', { class: 'dialog-body' }, ...content))
  return h('div', { class: 'backdrop', onclick: (e: Event) => { if (e.target === e.currentTarget) close() } }, panel)
}

function palette(): HTMLElement {
  const all = commands()
  let matches = all.filter((c) => !c.hidden)
  let cursor = 0
  const list = h('ul', { class: 'palette-list', role: 'listbox', id: 'palette-list' })
  const input = h('input', {
    class: 'field', type: 'text', placeholder: 'Type a command', 'aria-label': 'Command', role: 'combobox', 'aria-controls': 'palette-list', 'aria-expanded': 'true', spellcheck: 'false',
    oninput: () => filter(),
    onkeydown: (e: KeyboardEvent) => {
      if (e.key === 'ArrowDown') { cursor = Math.min(matches.length - 1, cursor + 1); draw(); e.preventDefault() }
      else if (e.key === 'ArrowUp') { cursor = Math.max(0, cursor - 1); draw(); e.preventDefault() }
      else if (e.key === 'Enter' && matches[cursor]) { run(matches[cursor]); e.preventDefault() }
    },
  })
  const run = (command: Command) => { store.set({ overlay: null }); command.run() }
  const filter = () => {
    const q = input.value.trim().toLowerCase()
    // Hidden entries appear only on an exact match.
    matches = all.filter((c) => (c.hidden ? q === c.label.toLowerCase() : !q || c.label.toLowerCase().includes(q)))
    cursor = 0
    draw()
  }
  const draw = () => {
    replace(list, matches.length ? matches.map((c, i) => h('li', {
      class: classes('palette-item', i === cursor && 'is-cursor'), role: 'option', 'aria-selected': String(i === cursor), id: `cmd-${c.id}`,
      onclick: () => run(c),
    }, h('span', null, c.label), c.hint ? h('kbd', null, c.hint) : null)) : h('li', { class: 'palette-empty' }, 'No command matches.'))
    input.setAttribute('aria-activedescendant', matches[cursor] ? `cmd-${matches[cursor].id}` : '')
  }
  draw()
  const element = h('div', { class: 'backdrop', onclick: (e: Event) => { if (e.target === e.currentTarget) store.set({ overlay: null }) } },
    h('div', { class: 'palette', role: 'dialog', 'aria-modal': 'true', 'aria-label': 'Command palette' }, input, list))
  queueMicrotask(() => input.focus())
  return element
}

function oracle(): HTMLElement {
  const result = store.get().result
  if (!result) return dialog('The Oracle', h('p', null, 'Open a completed scan first. The Oracle reports what the engine measured; it does not predict anything.'))
  const d = result.diagnostics
  const timing = (record: Record<string, number> | undefined) => record ? h('table', { class: 'grid' }, h('tbody', null,
    Object.entries(record).map(([k, v]) => h('tr', null, h('td', null, k.replace(/_/g, ' ')), h('td', { class: 'num right' }, duration(v)))))) : h('p', { class: 'muted' }, 'Not recorded.')

  // Invariants are recomputed here from the payload rather than trusted.
  const nodes = result.graph.nodes
  const layerOf = new Map(nodes.map((n) => [n.id, n.layer]))
  const sccOf = new Map(nodes.map((n) => [n.id, n.scc]))
  let downward = 0, sameScc = 0, violations = 0
  for (const e of result.graph.edges) {
    const a = layerOf.get(e.source)!, b = layerOf.get(e.target)!
    if (a > b) downward++
    else if (sccOf.get(e.source)! >= 0 && sccOf.get(e.source) === sccOf.get(e.target)) sameScc++
    else violations++
  }
  const positions = new Set(nodes.map((n) => `${n.layer}:${n.order}`))
  const frame = document.querySelector<HTMLCanvasElement>('.graph-canvas')?.dataset.drawMs
  return dialog('The Oracle',
    h('p', { class: 'muted' }, 'Measured during this scan, not estimated.'),
    h('div', { class: 'columns' },
      h('section', null, h('h3', null, 'Pipeline stages'), timing(d.stages_ms)),
      h('section', null, h('h3', null, 'Report construction'), timing(d.engine_ms))),
    h('section', null, h('h3', null, 'Parsers'), h('table', { class: 'grid' },
      h('thead', null, h('tr', null, ['Parser', 'Files', 'Cached', 'Failures', 'Lines', 'Parse time'].map((t) => h('th', null, t)))),
      h('tbody', null, Object.entries(d.parsers ?? {}).map(([name, s]) => h('tr', null, h('td', { class: 'mono' }, name),
        h('td', { class: 'num' }, String(s.files)), h('td', { class: 'num' }, String(s.cached)), h('td', { class: 'num' }, String(s.failures)),
        h('td', { class: 'num' }, s.lines.toLocaleString('en-US')), h('td', { class: 'num' }, duration(s.parse_ms))))))),
    h('section', null, h('h3', null, 'Graph invariants'), h('ul', { class: 'plain invariants' },
      h('li', null, `${plural(nodes.length, 'node')}, ${plural(result.graph.edges.length, 'edge')}, ${plural(result.graph.layers, 'layer')}; ${result.graph.is_dag ? 'acyclic' : `${plural(result.graph.cycles.length, 'cycle group')}`}`),
      h('li', null, `Edges pointing to a lower layer: ${downward}. Edges inside one cycle group: ${sameScc}. Other edges: ${violations} `, h('span', { class: violations ? 'bad' : 'good' }, violations ? '(invariant broken)' : '(holds)')),
      h('li', null, `Distinct (layer, position) slots: ${positions.size} of ${nodes.length} `, h('span', { class: positions.size === nodes.length ? 'good' : 'bad' }, positions.size === nodes.length ? '(no overlaps)' : '(overlap)')),
      h('li', null, `Largest cycle: ${d.graph?.largest_cycle ?? 0} modules. Strongly connected components: ${d.graph?.components ?? '—'}.`))),
    h('section', null, h('h3', null, 'Requests and cache'), h('p', null,
      `${d.requests?.total ?? 0} ${result.demo ? 'fixture' : 'GitHub'} requests, ${d.requests?.retries ?? 0} retries, rate limit remaining ${d.requests?.rate_limit_remaining ?? 'unknown'}. `,
      `${result.coverage.cache_hits} of ${result.coverage.source_files_analyzed} parse results reused by blob SHA.`,
      frame ? ` Last graph frame drew in ${frame} ms.` : '')))
}

function about(): HTMLElement {
  const version = store.get().config?.version ?? '—'
  const reveal = h('p', { class: 'muted', hidden: true },
    'Strongly connected components are computed with the algorithm from R. E. Tarjan, "Depth-first search and linear graph algorithms", SIAM Journal on Computing 1(2), 1972. The workbench runs it without recursion; Python’s stack would not survive a long import chain.')
  return dialog('About NOESIS',
    h('p', null, 'NOESIS inspects a GitHub repository without running it: it reads the tree, parses a budgeted set of source files, builds the import graph and records evidence with exact source locations.'),
    h('p', null, 'Every finding is a starting point for review. Missing evidence of a control does not mean the control is missing.'),
    h('p', null, 'Version ', h('button', { class: 'link mono', type: 'button', title: 'Where the cycles come from', onclick: () => { reveal.hidden = !reveal.hidden } }, version)),
    reveal,
    h('p', { class: 'muted small' }, 'Typefaces: Fira Sans and IBM Plex Mono, both under the SIL Open Font License.'))
}

function note42(): HTMLElement {
  return dialog('42',
    h('p', null, 'The answer is 42. The useful part is knowing which question was asked.'),
    h('p', null, 'This tool answers narrow ones: which modules import this file, which inspected lines call a sink, which files were never read. When a view seems to answer something broader, check its limitations section first.'))
}

export function overlays(): HTMLElement {
  const host = h('div', { class: 'overlay-host' })
  let previous: Element | null = null
  store.watch((s) => s.overlay, (overlay) => {
    if (overlay && !previous) previous = document.activeElement
    replace(host, overlay === 'palette' ? palette() : overlay === 'oracle' ? oracle() : overlay === 'about' ? about() : overlay === 'note42' ? note42() : null)
    if (overlay && overlay !== 'palette') host.querySelector<HTMLElement>('.dialog button')?.focus()
    if (!overlay && previous instanceof HTMLElement) { previous.focus(); previous = null }
  })
  return host
}
