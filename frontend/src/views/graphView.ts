// Dependency explorer on a 2D canvas.
//
// Canvas rather than SVG: the graph is redrawn on every pan and zoom frame,
// and with a few thousand edges an SVG scene graph spends its time in style
// and layout work that a canvas skips (BENCHMARKS.md, "Graph frame time").
// WebGL would be faster still but is not needed at these sizes.

import type { AnalysisResult, GraphEdge } from '../api/types.js'
import { classes, h, replace } from '../core/dom.js'
import { tuple } from '../core/store.js'
import { basename, band } from '../lib/format.js'
import {
  NODE_H, NODE_W, bounds, fit, hit, neighbour, positions, toScreen, toWorld, zoomAt, type Camera, type Positioned,
} from '../lib/graphLayout.js'
import { select, setCenter, store } from '../state.js'
import { empty, roleColor, ROLE_COLORS, SEVERITY_COLORS } from './common.js'
import { VirtualList } from './virtualList.js'

export const EDGE_KINDS: { kind: string; label: string; color: string; dash: number[] }[] = [
  { kind: 'static', label: 'import', color: '#66726F', dash: [] },
  { kind: 'from', label: 'from-import', color: '#66726F', dash: [] },
  { kind: 'require', label: 'require', color: '#7E8A86', dash: [] },
  { kind: 'reexport', label: 're-export', color: '#96AD99', dash: [6, 3, 1, 3] },
  { kind: 'type', label: 'type-only', color: '#55615E', dash: [2, 3] },
  { kind: 'dynamic', label: 'dynamic import', color: '#8FA8C2', dash: [5, 4] },
  { kind: 'side-effect', label: 'side-effect', color: '#55615E', dash: [1, 3] },
]
const EDGE_STYLE = new Map(EDGE_KINDS.map((style) => [style.kind, style]))

function primaryKind(edge: GraphEdge): string {
  for (const style of EDGE_KINDS) if (edge.kinds.includes(style.kind)) return style.kind
  return edge.kinds[0] ?? 'static'
}

interface Model {
  result: AnalysisResult
  points: Positioned[]
  byId: Map<string, Positioned>
  forward: Map<string, string[]>
  reverse: Map<string, string[]>
}

function model(result: AnalysisResult): Model {
  const points = positions(result.graph.nodes, result.graph.layers)
  const forward = new Map<string, string[]>()
  const reverse = new Map<string, string[]>()
  for (const edge of result.graph.edges) {
    if (!forward.has(edge.source)) forward.set(edge.source, [])
    if (!reverse.has(edge.target)) reverse.set(edge.target, [])
    forward.get(edge.source)!.push(edge.target)
    reverse.get(edge.target)!.push(edge.source)
  }
  return { result, points, byId: new Map(points.map((p) => [p.node.id, p])), forward, reverse }
}

export function graphView(): HTMLElement {
  const canvas = h('canvas', { class: 'graph-canvas', tabindex: '0', role: 'application', 'aria-label': 'Module dependency graph. Arrow keys move between modules, Enter opens dependency impact, plus and minus zoom, 0 fits the graph.' })
  const minimap = h('canvas', { class: 'graph-minimap', 'aria-hidden': 'true' })
  const stage = h('div', { class: 'graph-stage' }, canvas, minimap)
  const toolbar = h('div', { class: 'toolbar' })
  const legend = h('div', { class: 'legend' })
  const listHost = h('div', { class: 'graph-list', hidden: true })
  const root = h('section', { class: 'graph-view', 'aria-label': 'Dependency graph' }, toolbar, stage, legend, listHost)

  let m: Model | null = null
  let camera: Camera = { x: 0, y: 0, scale: 1 }
  let hover: string | null = null
  let query = ''
  let roleFilter = 'all'
  let cycleFocus = -1
  let listOpen = false
  const kinds = new Set(EDGE_KINDS.map((k) => k.kind))
  let frame = 0
  let width = 0
  let height = 0
  // A new graph is fitted on the first resize that gives the stage a real
  // size; the stage is hidden (0 × 0) while another tab is active.
  let needsFit = false

  const ctx = canvas.getContext('2d')!
  const mini = minimap.getContext('2d')!

  function request() {
    if (!frame) frame = requestAnimationFrame(() => { frame = 0; draw() })
  }

  function resize() {
    const rect = stage.getBoundingClientRect()
    const dpr = window.devicePixelRatio || 1
    width = Math.max(1, rect.width)
    height = Math.max(1, rect.height)
    canvas.width = Math.round(width * dpr)
    canvas.height = Math.round(height * dpr)
    canvas.style.width = `${width}px`
    canvas.style.height = `${height}px`
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    minimap.width = 168 * dpr
    minimap.height = 112 * dpr
    mini.setTransform(dpr, 0, 0, dpr, 0, 0)
    if (needsFit && m && rect.width > 1 && rect.height > 1) {
      needsFit = false
      fitAll()
    }
    request()
  }

  function fitAll() {
    if (!m || !width) return
    camera = fit(bounds(m.points), width, height)
    request()
  }

  function focusOn(id: string) {
    const p = m?.byId.get(id)
    if (!p) return
    camera = { ...camera, x: p.x - width / 2 / camera.scale, y: p.y - height / 2 / camera.scale }
    request()
  }

  function matches(id: string): boolean {
    return !query || id.toLowerCase().includes(query)
  }

  function highlight(): { focus: string | null; deps: Set<string>; dependents: Set<string> } {
    const focus = store.get().selected ?? hover
    const deps = new Set<string>()
    const dependents = new Set<string>()
    if (m && focus && m.byId.has(focus)) {
      for (const t of m.forward.get(focus) ?? []) deps.add(t)
      for (const s of m.reverse.get(focus) ?? []) dependents.add(s)
    }
    return { focus: focus && m?.byId.has(focus) ? focus : null, deps, dependents }
  }

  function draw() {
    const started = performance.now()
    ctx.clearRect(0, 0, width, height)
    if (!m) return
    const { focus, deps, dependents } = highlight()
    const selected = store.get().selected
    const s = camera.scale
    const visible = (p: Positioned) => {
      const [x, y] = toScreen(camera, p.x, p.y)
      return x > -NODE_W * s && x < width + NODE_W * s && y > -NODE_H * s && y < height + NODE_H * s
    }
    const dimmed = (id: string) =>
      (focus !== null && id !== focus && !deps.has(id) && !dependents.has(id)) ||
      (roleFilter !== 'all' && m!.byId.get(id)!.node.role !== roleFilter) ||
      (cycleFocus >= 0 && m!.byId.get(id)!.node.scc !== cycleFocus) ||
      (query !== '' && !matches(id))

    // Cycle groups: hatched band behind the members of each strongly connected component.
    m.result.graph.cycles.forEach((members, index) => {
      const pts = members.map((id) => m!.byId.get(id)).filter((p): p is Positioned => Boolean(p))
      if (!pts.length) return
      const b = bounds(pts)
      const [x0, y0] = toScreen(camera, b.minX - 10, b.minY - 18)
      const [x1, y1] = toScreen(camera, b.maxX + 10, b.maxY + 10)
      ctx.save()
      ctx.globalAlpha = cycleFocus === -1 || cycleFocus === index ? 1 : 0.3
      ctx.fillStyle = 'rgba(185, 86, 79, 0.07)'
      ctx.fillRect(x0, y0, x1 - x0, y1 - y0)
      ctx.beginPath()
      ctx.rect(x0, y0, x1 - x0, y1 - y0)
      ctx.clip()
      ctx.strokeStyle = 'rgba(185, 86, 79, 0.16)'
      ctx.lineWidth = 1
      for (let d = -(y1 - y0); d < x1 - x0; d += 9) {
        ctx.beginPath()
        ctx.moveTo(x0 + d, y1)
        ctx.lineTo(x0 + d + (y1 - y0), y0)
        ctx.stroke()
      }
      ctx.restore()
      ctx.strokeStyle = 'rgba(185, 86, 79, 0.55)'
      ctx.strokeRect(x0 + 0.5, y0 + 0.5, x1 - x0, y1 - y0)
      if (s > 0.35) {
        ctx.fillStyle = '#C9837C'
        ctx.font = '11px "Fira Sans", system-ui, sans-serif'
        ctx.textBaseline = 'alphabetic'
        ctx.fillText(`Cycle ${index + 1}: ${members.length} modules`, x0 + 2, y0 - 5)
      }
    })

    // Edges.
    for (const edge of m.result.graph.edges) {
      const kind = primaryKind(edge)
      if (!edge.kinds.some((k) => kinds.has(k))) continue
      const a = m.byId.get(edge.source)
      const b = m.byId.get(edge.target)
      if (!a || !b) continue
      if (!visible(a) && !visible(b)) {
        const [ax, ay] = toScreen(camera, a.x, a.y)
        const [bx, by] = toScreen(camera, b.x, b.y)
        if ((ax < 0 && bx < 0) || (ax > width && bx > width) || (ay < 0 && by < 0) || (ay > height && by > height)) continue
      }
      const style = EDGE_STYLE.get(kind) ?? EDGE_KINDS[0]
      const outgoing = focus !== null && edge.source === focus
      const incoming = focus !== null && edge.target === focus
      const faded = (focus !== null && !outgoing && !incoming) || dimmed(edge.source) && dimmed(edge.target)
      ctx.strokeStyle = outgoing ? '#96AD99' : incoming ? '#C78E5D' : style.color
      ctx.globalAlpha = faded ? 0.30 : outgoing || incoming ? 1 : 0.7
      ctx.lineWidth = outgoing || incoming ? 1.6 : 1
      ctx.setLineDash(style.dash.map((d) => d * Math.max(0.6, Math.min(1.4, s))))
      const [sx, sy] = toScreen(camera, a.x, a.y + (b.y > a.y ? NODE_H / 2 : b.y < a.y ? -NODE_H / 2 : 0))
      const [tx, ty] = toScreen(camera, b.x, b.y + (b.y > a.y ? -NODE_H / 2 : b.y < a.y ? NODE_H / 2 : 0))
      ctx.beginPath()
      ctx.moveTo(sx, sy)
      if (Math.abs(ty - sy) < 1) {
        // Same layer (cycle members): arc above.
        const lift = 30 * s + Math.abs(tx - sx) * 0.12
        ctx.bezierCurveTo(sx, sy - NODE_H * s / 2 - lift, tx, ty - NODE_H * s / 2 - lift, tx, ty - NODE_H * s / 2)
      } else {
        const mid = (sy + ty) / 2
        ctx.bezierCurveTo(sx, mid, tx, mid, tx, ty)
      }
      ctx.stroke()
      ctx.setLineDash([])
      if (s > 0.3) {
        const end = Math.abs(ty - sy) < 1 ? ty - NODE_H * s / 2 : ty
        const dir = Math.abs(ty - sy) < 1 || ty > sy ? 1 : -1
        ctx.fillStyle = ctx.strokeStyle
        ctx.beginPath()
        ctx.moveTo(tx, end)
        ctx.lineTo(tx - 3.5 * Math.min(s, 1.4), end - 6 * dir * Math.min(s, 1.4))
        ctx.lineTo(tx + 3.5 * Math.min(s, 1.4), end - 6 * dir * Math.min(s, 1.4))
        ctx.closePath()
        ctx.fill()
      }
    }
    ctx.globalAlpha = 1

    // Nodes.
    const labels = s >= 0.45
    ctx.font = `${Math.round(12 * Math.min(1.3, Math.max(0.85, s)))}px "IBM Plex Mono", ui-monospace, monospace`
    ctx.textBaseline = 'middle'
    for (const p of m.points) {
      if (!visible(p)) continue
      const [x, y] = toScreen(camera, p.x - NODE_W / 2, p.y - NODE_H / 2)
      const w = NODE_W * s
      const hgt = NODE_H * s
      const node = p.node
      const isSelected = node.id === selected
      ctx.globalAlpha = dimmed(node.id) && !isSelected ? 0.64 : 1
      ctx.fillStyle = isSelected ? '#2A3230' : deps.has(node.id) ? '#212A25' : dependents.has(node.id) ? '#2A241E' : '#1C2022'
      ctx.fillRect(x, y, w, hgt)
      ctx.fillStyle = roleColor(node.role)
      ctx.fillRect(x, y, Math.max(2, 3 * s), hgt)
      ctx.lineWidth = isSelected ? 2 : 1
      ctx.strokeStyle = isSelected ? '#96AD99' : deps.has(node.id) ? '#6F8A73' : dependents.has(node.id) ? '#9A7350' : node.inspected ? '#3E4749' : '#4A5452'
      ctx.setLineDash(node.inspected ? [] : [3, 3])
      ctx.strokeRect(x + 0.5, y + 0.5, w - 1, hgt - 1)
      ctx.setLineDash([])
      if (node.risk >= 40) {
        ctx.fillStyle = SEVERITY_COLORS[band(node.risk)]
        ctx.fillRect(x + w - 7 * s - 4, y + hgt / 2 - 3.5 * s, 7 * s, 7 * s)
      }
      if (labels) {
        ctx.fillStyle = node.inspected ? '#E8E6DF' : '#8B9693'
        const text = basename(node.id)
        const room = w - 22 * s
        let label = text
        while (label.length > 3 && ctx.measureText(label).width > room) label = label.slice(0, -2)
        if (label !== text) label = `${label.slice(0, -1)}…`
        ctx.fillText(label, x + 8 * s, y + hgt / 2 + 0.5)
      }
    }
    ctx.globalAlpha = 1
    drawMinimap()
    canvas.dataset.drawMs = (performance.now() - started).toFixed(2)
  }

  function drawMinimap() {
    const W = 168, H = 112
    mini.clearRect(0, 0, W, H)
    if (!m || !m.points.length) return
    const b = bounds(m.points)
    const scale = Math.min((W - 8) / (b.maxX - b.minX || 1), (H - 8) / (b.maxY - b.minY || 1))
    const ox = (W - (b.maxX - b.minX) * scale) / 2
    const oy = (H - (b.maxY - b.minY) * scale) / 2
    mini.fillStyle = '#1C2022'
    mini.fillRect(0, 0, W, H)
    for (const p of m.points) {
      mini.fillStyle = p.node.id === store.get().selected ? '#96AD99' : roleColor(p.node.role)
      mini.globalAlpha = p.node.inspected ? 0.9 : 0.45
      mini.fillRect(ox + (p.x - b.minX) * scale - 1, oy + (p.y - b.minY) * scale - 1, 2.5, 2.5)
    }
    mini.globalAlpha = 1
    const [vx0, vy0] = toWorld(camera, 0, 0)
    const [vx1, vy1] = toWorld(camera, width, height)
    mini.strokeStyle = '#E8E6DF'
    mini.lineWidth = 1
    mini.strokeRect(ox + (vx0 - b.minX) * scale, oy + (vy0 - b.minY) * scale, (vx1 - vx0) * scale, (vy1 - vy0) * scale)
    minimap.onpointerdown = (event) => {
      const r = minimap.getBoundingClientRect()
      const wx = (event.clientX - r.left - ox) / scale + b.minX
      const wy = (event.clientY - r.top - oy) / scale + b.minY
      camera = { ...camera, x: wx - width / 2 / camera.scale, y: wy - height / 2 / camera.scale }
      request()
    }
  }

  // Pointer interaction --------------------------------------------------------
  let drag: { x: number; y: number; cam: Camera; moved: boolean } | null = null
  canvas.addEventListener('pointerdown', (event) => {
    canvas.focus()
    canvas.setPointerCapture(event.pointerId)
    drag = { x: event.clientX, y: event.clientY, cam: camera, moved: false }
  })
  canvas.addEventListener('pointermove', (event) => {
    const r = canvas.getBoundingClientRect()
    if (drag) {
      const dx = event.clientX - drag.x
      const dy = event.clientY - drag.y
      if (Math.abs(dx) + Math.abs(dy) > 3) drag.moved = true
      camera = { ...drag.cam, x: drag.cam.x - dx / camera.scale, y: drag.cam.y - dy / camera.scale }
      request()
      return
    }
    if (!m) return
    const [wx, wy] = toWorld(camera, event.clientX - r.left, event.clientY - r.top)
    const found = hit(m.points, wx, wy)?.node.id ?? null
    if (found !== hover) {
      hover = found
      canvas.title = found ?? ''
      canvas.style.cursor = found ? 'pointer' : 'grab'
      if (!store.get().selected) request()
    }
  })
  canvas.addEventListener('pointerup', (event) => {
    const wasDrag = drag?.moved
    drag = null
    if (wasDrag || !m) return
    const r = canvas.getBoundingClientRect()
    const [wx, wy] = toWorld(camera, event.clientX - r.left, event.clientY - r.top)
    select(hit(m.points, wx, wy)?.node.id ?? null)
  })
  canvas.addEventListener('dblclick', () => {
    if (store.get().selected) setCenter('impact')
  })
  canvas.addEventListener('wheel', (event) => {
    event.preventDefault()
    const r = canvas.getBoundingClientRect()
    camera = zoomAt(camera, event.clientX - r.left, event.clientY - r.top, Math.exp(-event.deltaY * 0.0015))
    request()
  }, { passive: false })
  canvas.addEventListener('keydown', (event) => {
    if (!m) return
    const current = m.byId.get(store.get().selected ?? '') ?? null
    const directions: Record<string, 'up' | 'down' | 'left' | 'right'> = { ArrowUp: 'up', ArrowDown: 'down', ArrowLeft: 'left', ArrowRight: 'right' }
    if (directions[event.key]) {
      const next = current ? neighbour(m.points, current, directions[event.key]) : m.points[0]
      if (next) { select(next.node.id); focusOn(next.node.id) }
    } else if (event.key === 'Enter' && current) {
      setCenter('impact')
    } else if (event.key === '+' || event.key === '=') {
      camera = zoomAt(camera, width / 2, height / 2, 1.25); request()
    } else if (event.key === '-') {
      camera = zoomAt(camera, width / 2, height / 2, 0.8); request()
    } else if (event.key === '0') {
      fitAll()
    } else if (event.key === 'Escape') {
      select(null)
    } else return
    event.preventDefault()
  })

  // Toolbar, legend and list -----------------------------------------------------
  function renderToolbar() {
    if (!m) return replace(toolbar)
    const cycles = m.result.graph.cycles
    const roles = [...new Set(m.points.map((p) => p.node.role))].sort()
    const search = h('input', {
      class: 'field field-small', type: 'search', placeholder: 'Find module', 'aria-label': 'Find module in graph', value: query, spellcheck: 'false',
      oninput: (e: Event) => { query = (e.target as HTMLInputElement).value.trim().toLowerCase(); request() },
      onkeydown: (e: KeyboardEvent) => {
        if (e.key !== 'Enter' || !m) return
        const found = m.points.find((p) => matches(p.node.id))
        if (found) { select(found.node.id); focusOn(found.node.id) }
      },
    })
    replace(toolbar,
      search,
      h('label', { class: 'select-label' }, 'Component',
        h('select', { class: 'field field-small', onchange: (e: Event) => { roleFilter = (e.target as HTMLSelectElement).value; request() } },
          h('option', { value: 'all' }, 'All'), roles.map((role) => h('option', { value: role, selected: role === roleFilter }, role)))),
      h('label', { class: 'select-label' }, 'Cycles',
        h('select', {
          class: 'field field-small', disabled: !cycles.length,
          onchange: (e: Event) => {
            cycleFocus = Number((e.target as HTMLSelectElement).value)
            if (cycleFocus >= 0 && m) {
              const pts = cycles[cycleFocus].map((id) => m!.byId.get(id)!).filter(Boolean)
              camera = fit(bounds(pts), width, height, 80)
            }
            request()
          },
        }, h('option', { value: '-1' }, cycles.length ? `All (${cycles.length})` : 'None'),
        cycles.map((members, i) => h('option', { value: String(i), selected: i === cycleFocus }, `Cycle ${i + 1}: ${members.length} modules`)))),
      h('details', { class: 'edge-filter' }, h('summary', null, 'Edge types'),
        h('div', { class: 'edge-filter-body' }, EDGE_KINDS.map((style) => h('label', { class: 'check' },
          h('input', { type: 'checkbox', checked: kinds.has(style.kind), onchange: (e: Event) => { if ((e.target as HTMLInputElement).checked) kinds.add(style.kind); else kinds.delete(style.kind); request() } }),
          h('span', { class: 'edge-swatch', style: { borderTopColor: style.color, borderTopStyle: style.dash.length ? 'dashed' : 'solid' } }),
          style.label)))),
      h('span', { class: 'toolbar-spacer' }),
      h('button', { class: 'button button-quiet', type: 'button', onclick: fitAll, title: 'Fit graph (0)' }, 'Fit'),
      h('button', { class: classes('button button-quiet', listOpen && 'is-on'), type: 'button', 'aria-pressed': String(listOpen),
        onclick: () => { listOpen = !listOpen; listHost.hidden = !listOpen; stage.hidden = listOpen; renderToolbar(); renderList(); if (!listOpen) resize() } }, 'Module list'),
    )
  }

  function renderLegend() {
    if (!m) return replace(legend)
    const roles = [...new Set(m.points.map((p) => p.node.role))].sort()
    replace(legend,
      h('span', { class: 'legend-item' }, 'Arrow: importer to imported module. Upper layers import lower layers.'),
      h('span', { class: 'legend-item' }, h('span', { class: 'legend-box' }), 'Inspected'),
      h('span', { class: 'legend-item' }, h('span', { class: 'legend-box legend-dashed' }), 'Not inspected (import target only)'),
      h('span', { class: 'legend-item' }, h('span', { class: 'legend-hatch' }), 'Cycle group (strongly connected)'),
      h('span', { class: 'legend-item' }, 'Left stripe: component', roles.map((role) => h('span', { class: 'legend-role', title: role }, h('span', { class: 'swatch', style: { background: ROLE_COLORS[role] ?? ROLE_COLORS.core } }), role))),
      h('span', { class: 'legend-item' }, 'Square: review priority 40+'),
      h('span', { class: 'legend-item' }, h('span', { class: 'swatch', style: { background: '#96AD99' } }), 'imports of selection', h('span', { class: 'swatch', style: { background: '#C78E5D' } }), 'importers of selection'),
      h('span', { class: 'legend-item muted' }, 'Node size carries no meaning.'),
    )
  }

  let sortKey: 'id' | 'dependents' | 'in_degree' | 'out_degree' | 'evidence' = 'dependents'
  const list = new VirtualList(26, (index) => {
    const rows = sortedNodes()
    const node = rows[index]
    return h('div', { class: classes('mlist-row', node.id === store.get().selected && 'is-selected'), role: 'row', onclick: () => select(node.id) },
      h('span', { class: 'mono mlist-path', role: 'cell' }, node.id),
      h('span', { class: 'num', role: 'cell' }, String(node.dependents)),
      h('span', { class: 'num', role: 'cell' }, String(node.in_degree)),
      h('span', { class: 'num', role: 'cell' }, String(node.out_degree)),
      h('span', { class: 'num', role: 'cell' }, node.scc >= 0 ? String(node.scc + 1) : ''),
      h('span', { class: 'num', role: 'cell' }, node.evidence ? String(node.evidence) : ''))
  }, { role: 'rowgroup' })
  function sortedNodes() {
    const nodes = [...(m?.result.graph.nodes ?? [])]
    return nodes.sort((a, b) => sortKey === 'id' ? a.id.localeCompare(b.id) : (b[sortKey] as number) - (a[sortKey] as number) || a.id.localeCompare(b.id))
  }
  function renderList() {
    if (!listOpen || !m) return
    const head = (key: typeof sortKey, label: string) => h('button', { class: classes('mlist-head', sortKey === key && 'is-sorted'), type: 'button', role: 'columnheader', 'aria-sort': sortKey === key ? (key === 'id' ? 'ascending' : 'descending') : 'none', onclick: () => { sortKey = key; renderList() } }, label)
    replace(listHost, h('div', { class: 'mlist', role: 'table', 'aria-label': 'Modules in the graph' },
      h('div', { class: 'mlist-row mlist-header', role: 'row' }, head('id', 'Module'), head('dependents', 'Dependents'), head('in_degree', 'In'), head('out_degree', 'Out'), h('span', { role: 'columnheader' }, 'Cycle'), head('evidence', 'Evidence')),
      list.element))
    list.setCount(m.result.graph.nodes.length)
  }

  new ResizeObserver(() => resize()).observe(stage)

  store.watch((s) => s.result, (result) => {
    m = result && result.graph.nodes.length ? model(result) : null
    query = ''
    roleFilter = 'all'
    cycleFocus = -1
    stage.querySelector('.empty')?.remove()
    if (result && !m) stage.appendChild(empty('No module graph', 'No inspected Python, JavaScript or TypeScript file resolved an import to another repository file.'))
    renderToolbar()
    renderLegend()
    needsFit = true
    resize()
    renderList()
    request()
  })
  store.watch(tuple((s) => s.selected, (s) => s.center), ([selected, center]) => {
    if (center !== 'graph') return
    if (selected && m?.byId.has(selected)) {
      const p = m.byId.get(selected)!
      const [x, y] = toScreen(camera, p.x, p.y)
      if (x < 40 || y < 40 || x > width - 40 || y > height - 40) focusOn(selected)
    }
    if (listOpen) list.refresh()
    request()
  })
  return root
}
