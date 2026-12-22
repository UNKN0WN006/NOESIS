import type { RepoFile, SearchHit } from '../api/types.js'
import { classes, h, replace } from '../core/dom.js'
import { tuple } from '../core/store.js'
import { plural, repoName, timestamp } from '../lib/format.js'
import { flatten, type Row } from '../lib/tree.js'
import { compareWith, openScan, search, select, store, toggleExpanded, type LeftTab } from '../state.js'
import { empty, languageColor, scoreCell } from './common.js'
import { VirtualList } from './virtualList.js'

const ROW = 24

export function leftPane(): HTMLElement {
  const tabs: [LeftTab, string][] = [['files', 'Files'], ['search', 'Search'], ['history', 'History']]
  const tabBar = h('div', { class: 'tabs', role: 'tablist', 'aria-label': 'Workspace' })
  const body = h('div', { class: 'left-body' })
  const filesView = files()
  const searchView = searchPanel()
  const historyView = history()

  store.watch((s) => s.left, (active) => {
    replace(tabBar, ...tabs.map(([id, label]) => h('button', {
      class: classes('tab', id === active && 'is-active'), role: 'tab', 'aria-selected': String(id === active), id: `left-tab-${id}`,
      onclick: () => store.set({ left: id }),
    }, label)))
    replace(body, active === 'files' ? filesView : active === 'search' ? searchView : historyView)
    if (active === 'search') searchView.querySelector('input')?.focus()
  })
  return h('aside', { class: 'pane pane-left', 'aria-label': 'Repository' }, tabBar, body)
}

function coverage(files: readonly RepoFile[]): HTMLElement {
  const byLanguage = new Map<string, { total: number; inspected: number }>()
  for (const file of files) {
    if (!file.source || !file.language) continue
    const entry = byLanguage.get(file.language) ?? { total: 0, inspected: 0 }
    entry.total += 1
    entry.inspected += file.inspected ? 1 : 0
    byLanguage.set(file.language, entry)
  }
  const rows = [...byLanguage.entries()].sort((a, b) => b[1].total - a[1].total || a[0].localeCompare(b[0]))
  return h('div', { class: 'coverage', 'aria-label': 'Inspection coverage by language' },
    rows.map(([language, { total, inspected }]) => h('div', { class: 'coverage-row', title: `${inspected} of ${total} ${language} files inspected` },
      h('span', { class: 'swatch', style: { background: languageColor(language) } }),
      h('span', { class: 'coverage-lang' }, language),
      h('span', { class: 'coverage-bar' }, h('span', { style: { width: `${(100 * inspected) / total}%` } })),
      h('span', { class: 'num coverage-count' }, `${inspected}/${total}`),
    )),
  )
}

function files(): HTMLElement {
  let rows: Row[] = []
  let cursor = 0
  let filter = ''
  const input = h('input', { class: 'field field-small', type: 'search', placeholder: 'Filter paths', 'aria-label': 'Filter paths', spellcheck: 'false',
    oninput: (event: Event) => { filter = (event.target as HTMLInputElement).value; rebuild() } })
  const summary = h('div', { class: 'files-summary' })

  const list = new VirtualList(ROW, (index) => {
    const { node, depth } = rows[index]
    const selected = store.get().selected === node.path
    const expanded = node.kind === 'dir' && (Boolean(filter) || store.get().expanded.has(node.path))
    const meta = node.kind === 'dir'
      ? h('span', { class: 'num tree-meta', title: `${node.inspected} of ${node.sourceFiles} source files inspected` }, node.sourceFiles ? `${node.inspected}/${node.sourceFiles}` : '')
      : h('span', { class: 'tree-meta' },
        node.file.evidence ? h('span', { class: 'num tree-evidence', title: `${node.file.evidence} evidence rows` }, String(node.file.evidence)) : null,
        node.file.source ? h('span', { class: classes('dot', node.file.inspected ? 'dot-on' : 'dot-off'), title: node.file.inspected ? 'Inspected' : 'Not inspected: metadata only' }) : null)
    return h('div', {
      class: classes('tree-row', selected && 'is-selected', index === cursor && 'is-cursor', node.kind === 'dir' && 'is-dir'),
      role: 'treeitem', id: `tree-${index}`, 'aria-level': String(depth + 1), 'aria-selected': String(selected),
      'aria-expanded': node.kind === 'dir' ? String(expanded) : undefined,
      style: { paddingLeft: `${8 + depth * 14}px` },
      onclick: () => { cursor = index; activate(index) },
    },
    h('span', { class: 'caret', 'aria-hidden': 'true' }, node.kind === 'dir' ? (expanded ? '▾' : '▸') : ''),
    h('span', { class: classes('tree-name', node.kind === 'file' && 'mono') }, node.name),
    meta)
  }, { role: 'tree', tabindex: '0', 'aria-label': 'Repository files' })

  function activate(index: number) {
    const row = rows[index]
    if (!row) return
    if (row.node.kind === 'dir') toggleExpanded(row.node.path)
    else select(row.node.path)
  }

  function rebuild(followSelection = false) {
    const { tree, selected } = store.get()
    const cursorPath = rows[cursor]?.node.path
    rows = tree ? flatten(tree, store.get().expanded, filter) : []
    // Keep the cursor on the same row across expand/collapse; move it to
    // the selection only when the selection itself changed.
    const target = followSelection ? selected : cursorPath
    const at = target ? rows.findIndex((r) => r.node.path === target) : -1
    if (at >= 0) cursor = at
    cursor = Math.min(cursor, Math.max(0, rows.length - 1))
    list.setCount(rows.length)
    list.element.setAttribute('aria-activedescendant', `tree-${cursor}`)
  }

  list.element.addEventListener('keydown', (event) => {
    const row = rows[cursor]
    const move = (to: number) => { cursor = Math.max(0, Math.min(rows.length - 1, to)); list.reveal(cursor); list.element.setAttribute('aria-activedescendant', `tree-${cursor}`) }
    switch (event.key) {
      case 'ArrowDown': move(cursor + 1); break
      case 'ArrowUp': move(cursor - 1); break
      case 'Home': move(0); break
      case 'End': move(rows.length - 1); break
      case 'PageDown': move(cursor + 20); break
      case 'PageUp': move(cursor - 20); break
      case 'ArrowRight':
        if (row?.node.kind === 'dir' && !store.get().expanded.has(row.node.path)) toggleExpanded(row.node.path)
        else move(cursor + 1)
        break
      case 'ArrowLeft':
        if (row?.node.kind === 'dir' && store.get().expanded.has(row.node.path)) toggleExpanded(row.node.path)
        else move(rows.findLastIndex((r, i) => i < cursor && r.depth < (row?.depth ?? 0)))
        break
      case 'Enter': case ' ': activate(cursor); break
      default: return
    }
    event.preventDefault()
  })

  let lastSelected: string | null = null
  let lastTree: unknown = null
  store.watch(tuple((s) => s.tree, (s) => s.expanded, (s) => s.selected), ([tree, , selected]) => {
    const follow = selected !== lastSelected || tree !== lastTree
    lastSelected = selected
    lastTree = tree
    rebuild(follow)
    if (follow && selected) list.reveal(cursor)
    if (!follow) list.reveal(cursor)
    const result = store.get().result
    replace(summary, tree && result
      ? [coverage(result.files), h('p', { class: 'files-total' }, `${plural(result.coverage.files_indexed, 'file')}, ${plural(result.coverage.source_files_analyzed, 'file')} inspected`)]
      : [])
  })

  return h('div', { class: 'left-files' }, h('div', { class: 'left-tools' }, input), summary, list.element)
}

const KIND_LABEL: Record<SearchHit['kind'], string> = { symbol: 'Symbol', route: 'Route', file: 'File', evidence: 'Evidence' }

function searchPanel(): HTMLElement {
  const input = h('input', {
    class: 'field field-small', type: 'search', placeholder: 'Symbols, paths, routes, evidence', 'aria-label': 'Search the scan', spellcheck: 'false',
    oninput: (event: Event) => search((event.target as HTMLInputElement).value),
  })
  const help = h('p', { class: 'hint' }, 'Filters: ', h('code', null, 'kind:symbol'), ' ', h('code', null, 'cat:secret'), ' ', h('code', null, 'lang:python'), ' ', h('code', null, 'path:src/'))
  const results = h('div', { class: 'search-results', role: 'listbox', 'aria-label': 'Search results' })
  store.watch(tuple((s) => s.search, (s) => s.result), ([state, result]) => {
    if (input.value !== state.query) input.value = state.query
    if (!result) return replace(results, empty('No scan loaded', 'Search runs against the open scan.'))
    if (!state.query.trim()) return replace(results, empty('Type to search', 'Prefix matching on identifier words: "getus" finds getUserById.'))
    if (state.error) return replace(results, empty('Search failed', state.error))
    if (state.loading && !state.data) return replace(results, h('p', { class: 'hint' }, 'Searching…'))
    const data = state.data
    if (!data || !data.items.length) return replace(results, empty('No matches', 'Matching is on whole identifier words and their prefixes.'))
    replace(results,
      h('p', { class: 'hint num' }, `${data.total} matches${data.truncated ? `, first ${data.items.length} shown` : ''}`),
      data.items.map((hit) => h('button', {
        class: 'search-hit', type: 'button', role: 'option',
        onclick: () => select(hit.path, { center: hit.kind === 'file' ? undefined : 'outline' }),
      },
      h('span', { class: `search-kind kind-${hit.kind}` }, KIND_LABEL[hit.kind]),
      h('span', { class: classes('search-title', hit.kind !== 'evidence' && 'mono') }, hit.title),
      h('span', { class: 'search-loc mono' }, hit.line ? `${hit.path}:${hit.line}` : hit.path))))
  })
  return h('div', { class: 'left-search' }, h('div', { class: 'left-tools' }, input), help, results)
}

function history(): HTMLElement {
  const container = h('div', { class: 'history' })
  store.watch(tuple((s) => s.history, (s) => s.result), ([rows, result]) => {
    if (!rows.length) return replace(container, empty('No scans yet', 'Completed and failed scans are kept for the configured retention period.'))
    replace(container, rows.map((row) => {
      const current = result?.session_id === row.id
      const comparable = result && !current && row.status === 'completed' && row.repo_url === result.repo_url
      return h('div', { class: classes('history-row', current && 'is-current') },
        h('button', { class: 'history-open', type: 'button', onclick: () => { location.hash = `#/scan/${row.id}`; void openScan(row.id) } },
          h('span', { class: 'history-repo' }, repoName(row.repo_url), row.ref ? h('span', { class: 'mono muted' }, ` @ ${row.ref}`) : null),
          h('span', { class: 'history-meta' },
            h('span', { class: `status status-${row.status}` }, row.status),
            h('span', { class: 'mono muted' }, timestamp(row.created_at)),
            row.commit_sha ? h('span', { class: 'mono muted' }, row.commit_sha.slice(0, 7)) : null,
            row.score !== null ? scoreCell(row.score) : null)),
        comparable ? h('button', { class: 'button button-quiet', type: 'button', onclick: () => void compareWith(row.id), title: 'Compare the open scan against this one' }, 'Compare') : null)
    }))
  })
  return container
}

