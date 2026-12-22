// Review paths, dependency impact, module outline and scan comparison.

import type { Comparison, Impact, ModuleOutline, ReviewPath } from '../api/types.js'
import { classes, h, replace } from '../core/dom.js'
import { tuple } from '../core/store.js'
import { basename, bytes, plural, shortSha, timestamp } from '../lib/format.js'
import { compareWith, loadImpact, select, store } from '../state.js'
import { empty, header, mark, pathLink, roleColor, scoreCell } from './common.js'

const open = (path: string) => select(path)

export function pathsView(): HTMLElement {
  const list = h('div', { class: 'paths' })
  const root = h('section', { class: 'paths-view', 'aria-label': 'Review paths' },
    h('p', { class: 'note' }, 'Each path pairs an entry file with sink evidence in the entry itself or in a module it imports (up to four hops). An import shows that code is referenced, not that it runs for a given request.'),
    list)
  const flag = (observed: boolean, label: string) => h('span', { class: classes('flag', observed ? 'flag-on' : 'flag-off') }, `${label} ${observed ? 'observed' : 'not observed'}`)
  const item = (p: ReviewPath) => h('article', { class: classes('path', p.entry_file === store.get().selected && 'is-selected') },
    h('div', { class: 'path-head' }, scoreCell(p.risk_score),
      h('span', { class: 'mono path-route' }, p.method || p.route ? `${p.method ?? ''} ${p.route ?? ''}`.trim() : basename(p.entry_file)),
      h('span', { class: 'muted' }, `${p.confidence} confidence`)),
    h('ol', { class: 'chain', 'aria-label': 'Import chain' }, p.steps.map((step, i) => h('li', null,
      h('button', { class: 'link mono', type: 'button', title: step, onclick: () => open(step) }, i === p.steps.length - 1 && p.sink_line ? `${step}:${p.sink_line}` : step)))),
    h('div', { class: 'flags' }, flag(p.auth_observed, 'Auth'), flag(p.validation_observed, 'Validation'),
      p.sink_type ? h('span', { class: 'flag flag-sink' }, `${p.sink_type} sink`) : h('span', { class: 'flag' }, 'no sink within reach')),
    h('p', { class: 'path-rationale' }, p.rationale))
  store.watch(tuple((s) => s.result, (s) => s.selected), ([result]) => {
    if (!result) return replace(list)
    if (!result.attack_paths.length) return replace(list, empty('No review paths', 'No inspected file declares routes or matches an entry-point convention.'))
    replace(list, result.attack_paths.map(item))
  })
  return root
}

export function impactView(): HTMLElement {
  const body = h('div', { class: 'impact' })
  const root = h('section', { class: 'impact-view', 'aria-label': 'Dependency impact' }, body)
  const render = (data: Impact) => {
    const roles = Object.entries(data.affected_components).sort((a, b) => b[1] - a[1])
    const maxRole = Math.max(1, ...roles.map(([, n]) => n))
    return [
      h('div', { class: 'impact-title' }, h('h3', { class: 'mono' }, data.path), h('span', { class: 'muted' }, data.inspected ? 'inspected' : 'not inspected')),
      h('dl', { class: 'figures' },
        figure('Direct dependents', data.direct_dependents.length),
        figure('Transitive dependents', data.transitive_dependents.total),
        figure('Deepest chain', data.transitive_dependents.max_depth, 'hops'),
        figure('Direct dependencies', data.direct_dependencies.length),
        figure('Transitive dependencies', data.transitive_dependencies)),
      data.cycle_group.length ? h('div', { class: 'callout callout-cycle' }, h('strong', null, `Member of a ${data.cycle_group.length}-module cycle. `), 'Changing any member can affect the others through the cycle.',
        h('ul', { class: 'plain' }, data.cycle_group.map((p) => h('li', null, pathLink(p, open))))) : null,
      h('div', { class: 'columns' },
        h('section', null, header('Imported by'), list(data.direct_dependents.map((d) => [d.path, d.kinds.join(', ')]))),
        h('section', null, header('Imports'), list(data.direct_dependencies.map((d) => [d.path, d.kinds.join(', ')])))),
      h('section', null, header('Transitive dependents', h('span', { class: 'muted num' }, data.transitive_dependents.truncated ? `first ${data.transitive_dependents.items.length}` : '')),
        data.transitive_dependents.items.length
          ? h('ol', { class: 'depth-list' }, data.transitive_dependents.items.map((i) => h('li', null, h('span', { class: 'num depth' }, String(i.depth)), pathLink(i.path, open))))
          : h('p', { class: 'muted' }, 'No inspected module imports this file.')),
      roles.length ? h('section', null, header('Affected components'), h('div', { class: 'bars' }, roles.map(([role, n]) => h('div', { class: 'bar-row' },
        h('span', null, role), h('span', { class: 'bar' }, h('span', { style: { width: `${(100 * n) / maxRole}%`, background: roleColor(role) } })), h('span', { class: 'num' }, String(n)))))) : null,
      h('section', null, header('Coverage'), h('p', null, `${data.coverage.dependents_inspected} of ${data.coverage.dependents_total} dependents were inspected. ${plural(data.coverage.uninspected_source_files, 'source file')} in the repository were not inspected; any of them may import this module.`)),
      h('section', { class: 'limits' }, header('Limits of this view'), h('ul', null, data.limitations.map((l) => h('li', null, l)))),
    ]
  }
  store.watch(tuple((s) => s.impact, (s) => s.selected, (s) => s.center), ([impact, selected, center]) => {
    if (center !== 'impact') return
    if (!selected) return replace(body, empty('Select a module', 'Choose a file in the tree, the graph or the treemap to see what imports it.'))
    if (impact.path !== selected) { void loadImpact(); return replace(body, h('p', { class: 'hint' }, 'Loading…')) }
    if (impact.loading) return replace(body, h('p', { class: 'hint' }, 'Loading…'))
    if (impact.error) return replace(body, empty('Impact query failed', impact.error))
    if (impact.data && !impact.data.in_graph) return replace(body, empty(`${basename(selected)} is not in the import graph`, h('ul', { class: 'plain' }, impact.data.limitations.map((l) => h('li', null, l)))))
    if (impact.data) replace(body, render(impact.data))
  })
  return root
}

function figure(label: string, value: number, unit = ''): HTMLElement[] {
  return [h('dt', null, label), h('dd', { class: 'num' }, `${value.toLocaleString('en-US')}${unit ? ` ${unit}` : ''}`)]
}

function list(rows: [string, string][]): HTMLElement {
  if (!rows.length) return h('p', { class: 'muted' }, 'None in the graph.')
  return h('ul', { class: 'plain rel-list' }, rows.map(([path, detail]) => h('li', null, pathLink(path, open), h('span', { class: 'muted' }, detail))))
}

export function outlineView(): HTMLElement {
  const body = h('div', { class: 'outline' })
  const root = h('section', { class: 'outline-view', 'aria-label': 'Source inspection' }, body)
  const render = (module: ModuleOutline) => {
    const evidence = (store.get().result?.source_evidence ?? []).filter((e) => e.path === module.path)
    return [
      h('div', { class: 'impact-title' }, h('h3', { class: 'mono' }, module.path),
        h('span', { class: 'muted' }, `${module.language}, ${module.parser}${module.cached ? ', from cache' : ''}, ${plural(module.lines, 'line')}`)),
      module.parse_ok ? null : h('div', { class: 'callout callout-warn' }, h('strong', null, 'Parser fallback. '), `${module.parse_error}. Findings below come from line patterns and carry lower confidence.`),
      module.routes.length ? h('section', null, header('Routes'), h('table', { class: 'grid' },
        h('tbody', null, module.routes.map((r) => h('tr', null, h('td', { class: 'mono' }, r.method), h('td', { class: 'mono' }, r.path ?? ''), h('td', { class: 'mono muted' }, r.handler ?? ''), h('td', { class: 'num muted' }, `line ${r.line}`)))))) : null,
      h('section', null, header('Evidence', h('span', { class: 'muted num' }, String(evidence.length))),
        evidence.length ? h('table', { class: 'grid' }, h('tbody', null, evidence.map((e) => h('tr', null,
          h('td', { class: 'num' }, String(e.line)), h('td', null, mark(e.severity)), h('td', { class: `cat cat-${e.category}` }, e.category),
          h('td', null, e.title, h('code', { class: 'etable-snippet' }, e.evidence)))))) : h('p', { class: 'muted' }, 'No matching evidence in this file.'),
        module.signals_dropped ? h('p', { class: 'muted' }, `${module.signals_dropped} repeated signals beyond the per-category cap were dropped.`) : null),
      h('section', null, header('Imports', h('span', { class: 'muted num' }, String(module.imports.length))),
        module.imports.length ? h('table', { class: 'grid' }, h('tbody', null, module.imports.map((i) => h('tr', null,
          h('td', { class: 'num' }, String(i.line)), h('td', { class: 'mono' }, i.specifier), h('td', { class: 'muted' }, i.kind),
          h('td', null, i.target ? pathLink(i.target, open) : h('span', { class: 'muted' }, i.external ? `${i.resolution === 'stdlib' ? 'standard library' : 'package'} ${i.external}` : 'unresolved')),
          h('td', { class: 'muted' }, i.target ? i.resolution ?? '' : ''))))) : h('p', { class: 'muted' }, 'No imports.')),
      h('section', null, header('Symbols', h('span', { class: 'muted num' }, String(module.symbols.length))),
        module.symbols.length ? h('table', { class: 'grid' }, h('tbody', null, module.symbols.map((s) => h('tr', null,
          h('td', { class: 'num' }, s.end_line ? `${s.line}–${s.end_line}` : String(s.line)), h('td', { class: 'muted' }, s.kind), h('td', { class: 'mono' }, s.name),
          h('td', { class: 'muted' }, s.exported ? 'exported' : ''))))) : h('p', { class: 'muted' }, 'No top-level declarations.')),
    ]
  }
  store.watch(tuple((s) => s.result, (s) => s.selected), ([result, selected]) => {
    if (!result) return replace(body)
    if (!selected) return replace(body, empty('Select a file', 'The outline lists routes, evidence, imports and declarations extracted from an inspected file.'))
    const module = result.modules.find((m) => m.path === selected)
    if (module) return replace(body, render(module))
    const file = result.files.find((f) => f.path === selected)
    replace(body, empty(`${basename(selected)} was not inspected`, file
      ? `Only tree metadata is known: ${bytes(file.size)}, blob ${shortSha(file.sha)}. ${file.source ? 'It was outside the source budget or the per-file size limit.' : 'It is not a source file.'}`
      : 'The path is not part of this scan.'))
  })
  return root
}

export function compareView(): HTMLElement {
  const body = h('div', { class: 'compare' })
  const root = h('section', { class: 'compare-view', 'aria-label': 'Scan comparison' }, body)
  const section = (title: string, total: number, items: Node[]) => h('section', null, header(title, h('span', { class: 'num muted' }, String(total))),
    items.length ? h('ul', { class: 'plain rel-list' }, items) : h('p', { class: 'muted' }, 'None.'))
  const render = (c: Comparison) => [
    h('div', { class: 'compare-head' },
      h('div', null, h('span', { class: 'muted' }, 'Base '), h('span', { class: 'mono' }, shortSha(c.base.commit_sha)), h('span', { class: 'muted' }, ` ${timestamp(c.base.created_at)}`)),
      h('div', null, h('span', { class: 'muted' }, 'Open scan '), h('span', { class: 'mono' }, shortSha(c.head.commit_sha)), h('span', { class: 'muted' }, ` ${timestamp(c.head.created_at)}`)),
      h('div', null, h('span', { class: 'muted' }, 'Review priority '), h('span', { class: 'num' }, `${c.base.score} to ${c.head.score} (${c.score_delta >= 0 ? '+' : ''}${c.score_delta})`))),
    h('div', { class: 'columns' },
      section('New evidence', c.evidence.new.total, c.evidence.new.items.map((e) => h('li', { class: 'diff-row' },
        h('div', null, mark(e.severity), ' ', pathLink(e.path, open, e.line)),
        h('div', { class: 'diff-detail' }, e.title, e.file_in_base === false ? h('span', { class: 'muted' }, ' (new file)')
          : e.previously_inspected === false ? h('span', { class: 'muted' }, ' (file not inspected in base scan)') : null)))),
      ...([['newly_observed', 'Newly observed'], ['no_longer_observed', 'No longer observed'], ['removed_with_file', 'Removed with file'], ['unverified', 'Unverified'], ['unchanged', 'Unchanged']] as const).map(([key, label]) =>
        section(label, c.evidence[key]?.total ?? 0, (c.evidence[key]?.items ?? []).map((e) => h('li', { class: 'diff-row' },
          h('div', null, mark(e.severity), ' ', h('span', { class: 'mono' }, `${e.path}:${e.line}`)), h('div', { class: 'diff-detail' }, e.title)))))),
    h('div', { class: 'columns' },
      section('Added files', c.files.added.total, c.files.added.items.map((p) => h('li', null, pathLink(p, open)))),
      section('Modified files', c.files.modified.total, c.files.modified.items.map((p) => h('li', null, pathLink(p, open)))),
      section('Removed files', c.files.removed.total, c.files.removed.items.map((p) => h('li', null, h('span', { class: 'mono' }, p))))),
    h('div', { class: 'columns' },
      section('Import edges added', c.edges.added.total, c.edges.added.items.map((e) => h('li', null, h('span', { class: 'mono' }, `${e.source} → ${e.target}`)))),
      section('Import edges removed', c.edges.removed.total, c.edges.removed.items.map((e) => h('li', null, h('span', { class: 'mono' }, `${e.source} → ${e.target}`))))),
    section('Cycles introduced', c.cycles.introduced.length, c.cycles.introduced.map((g) => h('li', { class: 'mono' }, g.join(', ')))),
    section('Cycles no longer observed', c.cycles.resolved.length, c.cycles.resolved.map((g) => h('li', { class: 'mono' }, g.join(', ')))),
    h('section', { class: 'limits' }, header('How to read this'), h('ul', null, c.notes.map((n) => h('li', null, n)))),
  ]
  store.watch(tuple((s) => s.compare, (s) => s.history, (s) => s.result), ([state, history, result]) => {
    if (!result) return replace(body)
    const candidates = history.filter((r) => r.repo_url === result.repo_url && r.status === 'completed' && r.id !== result.session_id)
    const picker = h('div', { class: 'toolbar' }, h('label', { class: 'select-label' }, 'Compare against',
      h('select', { class: 'field field-small', disabled: !candidates.length, onchange: (e: Event) => { const id = (e.target as HTMLSelectElement).value; if (id) void compareWith(id) } },
        h('option', { value: '' }, candidates.length ? 'Choose a scan' : 'No other completed scan of this repository'),
        candidates.map((r) => h('option', { value: r.id, selected: r.id === state.baseId }, `${timestamp(r.created_at)} ${r.ref ?? ''} ${shortSha(r.commit_sha)}`)))))
    if (!state.baseId) return replace(body, picker, empty('Pick a base scan', 'Scan another branch, tag or commit of the same repository (ref field in the scan bar), then compare it here.'))
    if (state.loading) return replace(body, picker, h('p', { class: 'hint' }, 'Comparing…'))
    if (state.error) return replace(body, picker, empty('Comparison failed', state.error))
    if (state.data) replace(body, picker, render(state.data))
  })
  return root
}

