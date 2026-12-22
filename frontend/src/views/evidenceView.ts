import type { Category, Evidence, Severity } from '../api/types.js'
import { classes, h, replace } from '../core/dom.js'
import { tuple } from '../core/store.js'
import { select, store } from '../state.js'
import { empty, mark } from './common.js'
import { VirtualList } from './virtualList.js'

const CATEGORIES: Category[] = ['dangerous', 'secret', 'database', 'external', 'route', 'auth', 'validation', 'config']
const RANK: Record<Severity, number> = { critical: 0, high: 1, medium: 2, low: 3 }
type SortKey = 'severity' | 'location' | 'category'

export function evidenceView(): HTMLElement {
  let category: Category | 'all' = 'all'
  let text = ''
  let sortKey: SortKey = 'severity'
  let rows: Evidence[] = []

  const chips = h('div', { class: 'chips', role: 'group', 'aria-label': 'Evidence category' })
  const filter = h('input', { class: 'field field-small', type: 'search', placeholder: 'Filter title or path', 'aria-label': 'Filter evidence', spellcheck: 'false',
    oninput: (e: Event) => { text = (e.target as HTMLInputElement).value.toLowerCase(); refilter() } })
  const count = h('span', { class: 'muted num' })
  const head = h('div', { class: 'etable-row etable-head', role: 'row' })
  const list = new VirtualList(30, (index) => {
    const row = rows[index]
    return h('div', {
      class: classes('etable-row', row.path === store.get().selected && 'is-selected'), role: 'row', tabindex: '-1',
      onclick: () => select(row.path, { center: 'outline' }),
    },
    h('span', { role: 'cell' }, mark(row.severity)),
    h('span', { role: 'cell', class: `cat cat-${row.category}` }, row.category),
    h('span', { role: 'cell', class: 'mono etable-loc', title: `${row.path}:${row.line}` }, `${row.path}:${row.line}`),
    h('span', { role: 'cell', class: 'etable-title' }, row.title, h('code', { class: 'etable-snippet' }, row.evidence)),
    h('span', { role: 'cell', class: 'etable-method', title: `Detected by ${row.method}; rule ${row.rule}` }, `${row.method}, ${row.confidence}`))
  }, { role: 'rowgroup' })

  const body = h('div', { class: 'etable', role: 'table', 'aria-label': 'Source evidence' }, head, list.element)
  const root = h('section', { class: 'evidence-view', 'aria-label': 'Evidence' },
    h('div', { class: 'toolbar' }, chips, filter, h('span', { class: 'toolbar-spacer' }), count), body)

  function headCell(key: SortKey | null, label: string) {
    if (!key) return h('span', { role: 'columnheader' }, label)
    return h('button', { class: classes('mlist-head', sortKey === key && 'is-sorted'), type: 'button', role: 'columnheader', 'aria-sort': sortKey === key ? 'ascending' : 'none', onclick: () => { sortKey = key; refilter() } }, label)
  }

  function refilter() {
    const result = store.get().result
    const all = result?.source_evidence ?? []
    rows = all.filter((e) => (category === 'all' || e.category === category) && (!text || e.title.toLowerCase().includes(text) || e.path.toLowerCase().includes(text) || e.evidence.toLowerCase().includes(text)))
    rows.sort((a, b) => sortKey === 'severity'
      ? RANK[a.severity] - RANK[b.severity] || a.path.localeCompare(b.path) || a.line - b.line
      : sortKey === 'category' ? a.category.localeCompare(b.category) || a.path.localeCompare(b.path) || a.line - b.line
        : a.path.localeCompare(b.path) || a.line - b.line)
    const counts = new Map<string, number>()
    for (const e of all) counts.set(e.category, (counts.get(e.category) ?? 0) + 1)
    replace(chips,
      h('button', { class: classes('chip', category === 'all' && 'is-on'), type: 'button', 'aria-pressed': String(category === 'all'), onclick: () => { category = 'all'; refilter() } }, 'All ', h('span', { class: 'num' }, String(all.length))),
      CATEGORIES.filter((c) => counts.has(c)).map((c) => h('button', { class: classes('chip', `cat-${c}`, category === c && 'is-on'), type: 'button', 'aria-pressed': String(category === c), onclick: () => { category = c; refilter() } }, `${c} `, h('span', { class: 'num' }, String(counts.get(c))))))
    replace(head, headCell('severity', ''), headCell('category', 'Category'), headCell('location', 'Location'), headCell(null, 'Observation'), headCell(null, 'Method'))
    count.textContent = `${rows.length} of ${all.length}${result?.coverage.evidence_truncated ? ` (${result.coverage.evidence_truncated} dropped by cap)` : ''}`
    body.querySelector('.empty')?.remove()
    if (!rows.length) body.appendChild(empty(all.length ? 'No rows match the filter' : 'No matching evidence in inspected files', all.length ? undefined : 'Evidence is collected only from inspected files; uninspected files are listed in the file tree with a hollow dot.'))
    list.setCount(rows.length)
  }

  store.watch((s) => s.result, () => { category = 'all'; text = ''; filter.value = ''; refilter() })
  store.watch(tuple((s) => s.selected, (s) => s.center), ([, center]) => { if (center === 'evidence') list.refresh() })
  return root
}
