import type { RepoFile } from '../api/types.js'
import { classes, h, replace } from '../core/dom.js'
import { tuple } from '../core/store.js'
import { band, plural } from '../lib/format.js'
import { layoutHierarchy, type Tile, type TreeNode } from '../lib/squarify.js'
import type { DirNode, Node } from '../lib/tree.js'
import { select, store } from '../state.js'
import { empty, languageColor, LANGUAGE_COLORS, SEVERITY_COLORS } from './common.js'

type Mode = 'language' | 'priority' | 'evidence'
const EVIDENCE_RAMP = ['#293B43', '#385768', '#526F81', '#927449', '#AE8444']
const NOT_INSPECTED = '#24292B'

function evidenceColor(file: RepoFile): string {
  if (!file.inspected) return NOT_INSPECTED
  const n = file.evidence
  return EVIDENCE_RAMP[n === 0 ? 0 : n <= 2 ? 1 : n <= 5 ? 2 : n <= 10 ? 3 : 4]
}

function fill(file: RepoFile, mode: Mode): string {
  if (mode === 'language') return languageColor(file.language)
  if (mode === 'evidence') return evidenceColor(file)
  if (!file.source) return NOT_INSPECTED
  const level = band(file.risk)
  return level === 'low' ? '#3A4442' : SEVERITY_COLORS[level]
}

function toTree(node: Node): TreeNode<Node> {
  if (node.kind === 'file') return { size: node.file.size, data: node }
  return { size: node.size, data: node, children: node.children.map(toTree) }
}

export function treemapView(): HTMLElement {
  const canvas = h('canvas', { class: 'treemap-canvas', tabindex: '0', 'aria-label': 'File size treemap. Arrow keys move between files, Enter selects, Backspace goes up a directory.' })
  const tooltip = h('div', { class: 'tooltip', hidden: true })
  const stage = h('div', { class: 'treemap-stage' }, canvas, tooltip)
  const toolbar = h('div', { class: 'toolbar' })
  const legend = h('div', { class: 'legend' })
  const root = h('section', { class: 'treemap-view', 'aria-label': 'Treemap' }, toolbar, stage, legend)
  const ctx = canvas.getContext('2d')!

  let mode: Mode = 'language'
  let rootPath = ''
  let tiles: Tile<Node>[] = []
  let leaves: Tile<Node>[] = []
  let width = 0
  let height = 0
  let hover: Tile<Node> | null = null

  function currentRoot(): DirNode | null {
    let node: DirNode | null = store.get().tree
    if (!node || !rootPath) return node
    for (const part of rootPath.split('/')) {
      const next: Node | undefined = node.children.find((c) => c.kind === 'dir' && c.name === part)
      if (!next || next.kind !== 'dir') return store.get().tree
      node = next
    }
    return node
  }

  function zeroByte(node: DirNode): number {
    let count = 0
    for (const child of node.children) count += child.kind === 'dir' ? zeroByte(child) : child.file.size === 0 ? 1 : 0
    return count
  }

  function layout() {
    const dir = currentRoot()
    tiles = dir && width > 0 ? layoutHierarchy(toTree(dir), { x: 0, y: 0, w: width, h: height }) : []
    leaves = tiles.filter((t) => t.leaf && t.data.kind === 'file')
    draw()
  }

  function draw() {
    ctx.clearRect(0, 0, width, height)
    const selected = store.get().selected
    for (const tile of leaves) {
      const { x, y, w, h: hh } = tile.rect
      const node = tile.data
      if (node.kind !== 'file') continue
      ctx.fillStyle = fill(node.file, mode)
      ctx.fillRect(x, y, w, hh)
      // Gaps are drawn over the tile so they never take area from it.
      ctx.strokeStyle = '#141719'
      ctx.lineWidth = 1
      ctx.strokeRect(x + 0.5, y + 0.5, w - 1, hh - 1)
      if (w > 56 && hh > 18) {
        ctx.fillStyle = mode === 'language' ? '#141719' : '#E8E6DF'
        ctx.font = '11px "IBM Plex Mono", ui-monospace, monospace'
        ctx.textBaseline = 'top'
        let label = node.name
        while (label.length > 2 && ctx.measureText(label).width > w - 8) label = label.slice(0, -2)
        if (label !== node.name) label = `${label.slice(0, -1)}…`
        ctx.fillText(label, x + 4, y + 4)
      }
    }
    // Directory outlines and names, over the leaves.
    for (const tile of tiles) {
      if (tile.leaf || tile.depth === 0 || tile.depth > 2) continue
      const { x, y, w, h: hh } = tile.rect
      ctx.strokeStyle = tile.depth === 1 ? '#8B9693' : '#4A5452'
      ctx.lineWidth = tile.depth === 1 ? 1.5 : 1
      ctx.strokeRect(x + 0.75, y + 0.75, w - 1.5, hh - 1.5)
      if (tile.depth === 1 && w > 70 && hh > 30) {
        const name = `${tile.data.name}/`
        ctx.font = '500 11px "Fira Sans", system-ui, sans-serif'
        const tw = Math.min(w - 4, ctx.measureText(name).width + 8)
        ctx.fillStyle = 'rgba(20, 23, 25, 0.86)'
        ctx.fillRect(x + 2, y + hh - 18, tw, 16)
        ctx.fillStyle = '#E8E6DF'
        ctx.textBaseline = 'middle'
        ctx.fillText(name, x + 6, y + hh - 10, w - 10)
      }
    }
    const chosen = leaves.find((t) => t.data.path === selected)
    for (const [tile, color] of [[hover, '#E8E6DF'], [chosen, '#96AD99']] as const) {
      if (!tile) continue
      ctx.strokeStyle = color
      ctx.lineWidth = 2
      ctx.strokeRect(tile.rect.x + 1, tile.rect.y + 1, tile.rect.w - 2, tile.rect.h - 2)
    }
  }

  function resize() {
    const rect = stage.getBoundingClientRect()
    const dpr = window.devicePixelRatio || 1
    width = Math.max(1, Math.floor(rect.width))
    height = Math.max(1, Math.floor(rect.height))
    canvas.width = width * dpr
    canvas.height = height * dpr
    canvas.style.width = `${width}px`
    canvas.style.height = `${height}px`
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0)
    layout()
  }

  function at(event: MouseEvent): Tile<Node> | null {
    const r = canvas.getBoundingClientRect()
    const x = event.clientX - r.left
    const y = event.clientY - r.top
    return leaves.find((t) => x >= t.rect.x && x < t.rect.x + t.rect.w && y >= t.rect.y && y < t.rect.y + t.rect.h) ?? null
  }

  canvas.addEventListener('mousemove', (event) => {
    const tile = at(event)
    if (tile !== hover) { hover = tile; draw() }
    if (!tile || tile.data.kind !== 'file') { tooltip.hidden = true; return }
    const file = tile.data.file
    replace(tooltip,
      h('div', { class: 'mono' }, file.path),
      h('div', { class: 'num' }, `${file.size.toLocaleString('en-US')} bytes`),
      h('div', null, file.inspected ? `Inspected, ${plural(file.evidence, 'evidence row')}` : file.source ? 'Not inspected' : 'Not source code'))
    tooltip.hidden = false
    const r = stage.getBoundingClientRect()
    tooltip.style.left = `${Math.min(event.clientX - r.left + 14, r.width - 260)}px`
    tooltip.style.top = `${Math.min(event.clientY - r.top + 14, r.height - 70)}px`
  })
  canvas.addEventListener('mouseleave', () => { hover = null; tooltip.hidden = true; draw() })
  canvas.addEventListener('click', (event) => { const tile = at(event); if (tile) select(tile.data.path) })
  canvas.addEventListener('dblclick', (event) => {
    const tile = at(event)
    if (!tile) return
    const relative = rootPath ? tile.data.path.slice(rootPath.length + 1) : tile.data.path
    const first = relative.split('/')[0]
    if (relative.includes('/')) { rootPath = rootPath ? `${rootPath}/${first}` : first; renderToolbar(); layout() }
  })
  canvas.addEventListener('keydown', (event) => {
    if (event.key === 'Backspace' && rootPath) {
      rootPath = rootPath.includes('/') ? rootPath.slice(0, rootPath.lastIndexOf('/')) : ''
      renderToolbar(); layout(); event.preventDefault(); return
    }
    const order = [...leaves].sort((a, b) => a.rect.y - b.rect.y || a.rect.x - b.rect.x)
    if (!order.length) return
    const current = order.find((t) => t.data.path === store.get().selected)
    const centre = (t: Tile<Node>) => [t.rect.x + t.rect.w / 2, t.rect.y + t.rect.h / 2]
    const dirs: Record<string, [number, number]> = { ArrowRight: [1, 0], ArrowLeft: [-1, 0], ArrowDown: [0, 1], ArrowUp: [0, -1] }
    if (dirs[event.key]) {
      if (!current) { select(order[0].data.path); event.preventDefault(); return }
      const [cx, cy] = centre(current)
      const [dx, dy] = dirs[event.key]
      let best: Tile<Node> | null = null
      let score = Infinity
      for (const t of order) {
        if (t === current) continue
        const [tx, ty] = centre(t)
        const along = (tx - cx) * dx + (ty - cy) * dy
        if (along <= 0) continue
        const across = Math.abs((tx - cx) * dy) + Math.abs((ty - cy) * dx)
        if (along + across * 2 < score) { score = along + across * 2; best = t }
      }
      if (best) select(best.data.path)
      event.preventDefault()
    }
  })

  function renderToolbar() {
    const crumbs = rootPath ? rootPath.split('/') : []
    replace(toolbar,
      h('nav', { class: 'crumbs', 'aria-label': 'Treemap root' },
        h('button', { class: 'link', type: 'button', onclick: () => { rootPath = ''; renderToolbar(); layout() } }, 'repository'),
        crumbs.map((part, i) => [h('span', { class: 'muted' }, '/'), h('button', { class: 'link mono', type: 'button', onclick: () => { rootPath = crumbs.slice(0, i + 1).join('/'); renderToolbar(); layout() } }, part)])),
      h('span', { class: 'toolbar-spacer' }),
      h('div', { class: 'segmented', role: 'radiogroup', 'aria-label': 'Colour' },
        h('span', { class: 'muted' }, 'Colour'),
        ([['language', 'Language'], ['priority', 'Review priority'], ['evidence', 'Evidence']] as [Mode, string][]).map(([id, label]) =>
          h('button', { class: classes('segment', mode === id && 'is-on'), type: 'button', role: 'radio', 'aria-checked': String(mode === id), onclick: () => { mode = id; renderToolbar(); renderLegend(); draw() } }, label))))
  }

  function renderLegend() {
    const dir = currentRoot()
    const zeros = dir ? zeroByte(dir) : 0
    const colour = mode === 'language'
      ? Object.entries(LANGUAGE_COLORS).map(([language, color]) => h('span', { class: 'legend-role' }, h('span', { class: 'swatch', style: { background: color } }), language))
      : mode === 'priority'
        ? [['low', '#3A4442'], ['medium', SEVERITY_COLORS.medium], ['high', SEVERITY_COLORS.high], ['critical', SEVERITY_COLORS.critical]].map(([label, color]) => h('span', { class: 'legend-role' }, h('span', { class: 'swatch', style: { background: color } }), label))
        : [['0', EVIDENCE_RAMP[0]], ['1–2', EVIDENCE_RAMP[1]], ['3–5', EVIDENCE_RAMP[2]], ['6–10', EVIDENCE_RAMP[3]], ['11+', EVIDENCE_RAMP[4]]].map(([label, color]) => h('span', { class: 'legend-role' }, h('span', { class: 'swatch', style: { background: color } }), label))
    replace(legend,
      h('span', { class: 'legend-item' }, 'Area is proportional to file size in bytes.'),
      h('span', { class: 'legend-item' }, mode === 'language' ? 'Colour: language' : mode === 'priority' ? 'Colour: review priority band' : 'Colour: evidence rows per inspected file', colour),
      mode !== 'language' ? h('span', { class: 'legend-item' }, h('span', { class: 'swatch', style: { background: NOT_INSPECTED, outline: '1px solid #3A4245' } }), 'not inspected') : null,
      zeros ? h('span', { class: 'legend-item muted' }, `${plural(zeros, 'empty file')} not drawn (zero area).`) : null,
      h('span', { class: 'legend-item muted' }, 'Double-click to open a directory; Backspace goes up.'))
  }

  new ResizeObserver(resize).observe(stage)
  store.watch((s) => s.tree, (tree) => {
    rootPath = ''
    stage.querySelector('.empty')?.remove()
    if (!tree || !tree.size) stage.appendChild(empty('Nothing to draw', 'The scan has no files with a non-zero size.'))
    renderToolbar()
    renderLegend()
    layout()
  })
  store.watch(tuple((s) => s.selected, (s) => s.center), ([, center]) => { if (center === 'treemap') draw() })
  return root
}
