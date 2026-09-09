import React, { useEffect, useMemo, useRef, useState } from 'react'
import type { Severity, TopologyEdge, TopologyNode } from '../lib/types'

type Point = TopologyNode & { x: number; y: number; radius: number }

const CANVAS_WIDTH = 1600
const CANVAS_HEIGHT = 1080
const MIN_ZOOM = 0.7
const MAX_ZOOM = 1.95

const severityRank: Record<Severity, number> = { low: 0, medium: 1, high: 2, critical: 3 }

function nodeRadius(node: TopologyNode) {
  if (node.kind === 'core') return 72
  if (node.kind === 'component') return 34 + Math.min(12, Math.sqrt(node.size_bytes / 7000))
  return 12 + Math.min(14, Math.sqrt(node.size_bytes / 3800)) + node.risk_score / 25
}

function tone(severity: Severity) {
  if (severity === 'critical') return 'topology-critical'
  if (severity === 'high') return 'topology-high'
  if (severity === 'medium') return 'topology-medium'
  return 'topology-low'
}

function fileLabel(point: Point) {
  const base = point.label || point.path || ''
  if (!base) return ''
  return base.length > 18 ? `${base.slice(0, 16)}…` : base
}

function layout(nodes: TopologyNode[]): Point[] {
  const core = nodes.find((node) => node.kind === 'core')
  const components = nodes.filter((node) => node.kind === 'component')
  const files = nodes.filter((node) => node.kind === 'file')
  const points: Point[] = []
  const centerX = CANVAS_WIDTH / 2
  const centerY = CANVAS_HEIGHT / 2

  if (core) points.push({ ...core, x: centerX, y: centerY, radius: nodeRadius(core) })

  const componentPoint = new Map<string, { x: number; y: number; angle: number }>()
  components.forEach((component, index) => {
    const angle = -Math.PI / 2 + (Math.PI * 2 * index) / Math.max(components.length, 1)
    const radial = index % 2 ? 340 : 385
    const x = centerX + Math.cos(angle) * radial
    const y = centerY + Math.sin(angle) * radial
    componentPoint.set(component.id, { x, y, angle })
    points.push({ ...component, x, y, radius: nodeRadius(component) })
  })

  const grouped = new Map<string, TopologyNode[]>()
  files.forEach((file) => {
    const key = `component:${file.component || 'core'}`
    grouped.set(key, [...(grouped.get(key) || []), file])
  })

  grouped.forEach((group, componentId) => {
    const anchor = componentPoint.get(componentId)
    if (!anchor) return
    group.forEach((file, index) => {
      const spread = (index - (group.length - 1) / 2) * 0.22
      const angle = anchor.angle + spread
      const radial = 152 + (index % 3) * 38 + Math.floor(index / 6) * 20
      points.push({
        ...file,
        x: anchor.x + Math.cos(angle) * radial,
        y: anchor.y + Math.sin(angle) * radial,
        radius: nodeRadius(file),
      })
    })
  })

  return points
}

export function SystemTopology({ nodes = [], edges = [] }: { nodes?: TopologyNode[]; edges?: TopologyEdge[] }) {
  const scrollRef = useRef<HTMLDivElement>(null)
  const points = useMemo(() => layout(nodes), [nodes])
  const byId = useMemo(() => new Map(points.map((point) => [point.id, point])), [points])
  const risky = useMemo(
    () => [...points].filter((point) => point.kind === 'file').sort((a, b) => severityRank[b.severity] - severityRank[a.severity] || b.risk_score - a.risk_score),
    [points]
  )
  const [selectedId, setSelectedId] = useState('')
  const [zoom, setZoom] = useState(1)

  useEffect(() => {
    setSelectedId((current) => current && byId.has(current) ? current : (risky[0]?.id || points[0]?.id || ''))
  }, [byId, points, risky])

  const selected = byId.get(selectedId) || risky[0] || points[0]

  function setClampedZoom(next: number) {
    setZoom(Math.min(MAX_ZOOM, Math.max(MIN_ZOOM, Number(next.toFixed(2)))))
  }

  function zoomIn() { setClampedZoom(zoom + 0.15) }
  function zoomOut() { setClampedZoom(zoom - 0.15) }
  function zoomReset() { setZoom(1) }
  function scrollToStart() {
    const panel = scrollRef.current
    if (!panel) return
    panel.scrollTo({ left: 0, top: 0, behavior: 'smooth' })
  }

  return (
    <section className="instrument topology-shell">
      <div className="panel-head panel-head-spread">
        <div>
          <div className="eyebrow">System topology / structural evidence</div>
          <h2>Repository attack-surface map</h2>
          <p className="panel-copy">Zoom and scroll the graph to inspect structural weight, resolved local imports and higher-risk nodes inside one continuous system view.</p>
        </div>
        <div className="panel-actions">
          <div className="panel-meta">{nodes.length} nodes · {edges.length} relations</div>
          <div className="topology-tools">
            <button type="button" onClick={zoomOut}>−</button>
            <button type="button" onClick={zoomReset}>{Math.round(zoom * 100)}%</button>
            <button type="button" onClick={zoomIn}>+</button>
            <button type="button" onClick={scrollToStart}>origin</button>
          </div>
        </div>
      </div>

      <div className="topology-grid">
        <div className="topology-stage">
          <div className="topology-stage-head">
            <span>core → component → file</span>
            <span>scrollable canvas</span>
          </div>
          <div className="topology-scroll" ref={scrollRef}>
            <div style={{ width: `${CANVAS_WIDTH * zoom}px`, height: `${CANVAS_HEIGHT * zoom}px` }}>
              <svg
                width={CANVAS_WIDTH}
                height={CANVAS_HEIGHT}
                role="img"
                aria-label="Repository topology graph"
                style={{ transform: `scale(${zoom})`, transformOrigin: 'top left' }}
              >
                <defs>
                  <filter id="dangerGlow"><feGaussianBlur stdDeviation="5" result="blur" /><feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge></filter>
                </defs>
                <rect x="0" y="0" width={CANVAS_WIDTH} height={CANVAS_HEIGHT} fill="#090c0f" />
                <g className="topology-gridlines">
                  {Array.from({ length: 15 }).map((_, index) => <line key={`v-${index}`} x1={index * 110} y1="0" x2={index * 110} y2={CANVAS_HEIGHT} className="topology-guide" />)}
                  {Array.from({ length: 10 }).map((_, index) => <line key={`h-${index}`} x1="0" y1={index * 110} x2={CANVAS_WIDTH} y2={index * 110} className="topology-guide" />)}
                  <line x1={CANVAS_WIDTH / 2} y1="0" x2={CANVAS_WIDTH / 2} y2={CANVAS_HEIGHT} className="topology-axis-line" />
                  <line x1="0" y1={CANVAS_HEIGHT / 2} x2={CANVAS_WIDTH} y2={CANVAS_HEIGHT / 2} className="topology-axis-line" />
                </g>
                <g className="topology-edges">
                  {edges.map((edge, index) => {
                    const a = byId.get(edge.source)
                    const b = byId.get(edge.target)
                    if (!a || !b) return null
                    return <line key={`${edge.source}-${edge.target}-${index}`} x1={a.x} y1={a.y} x2={b.x} y2={b.y} className={`edge edge-${edge.relation} ${edge.severity === 'critical' ? 'edge-danger' : ''}`} />
                  })}
                </g>
                {points.map((point) => {
                  const active = selected?.id === point.id
                  const label = point.kind === 'file' ? fileLabel(point) : point.label.slice(0, 18)
                  return (
                    <g key={point.id} className={`topology-node ${tone(point.severity)} ${active ? 'is-active' : ''}`} onClick={() => setSelectedId(point.id)}>
                      {point.severity === 'critical' && <circle cx={point.x} cy={point.y} r={point.radius + 18} className="danger-halo" />}
                      {point.blast_radius > 58 && point.kind !== 'core' && <circle cx={point.x} cy={point.y} r={point.radius + point.blast_radius / 4.3} className="blast-ring" />}
                      {point.kind === 'core'
                        ? <rect x={point.x - point.radius} y={point.y - point.radius} width={point.radius * 2} height={point.radius * 2} rx="18" className="node-shape core-shape" />
                        : <circle cx={point.x} cy={point.y} r={point.radius} className="node-shape" filter={point.severity === 'critical' ? 'url(#dangerGlow)' : undefined} />}
                      <text x={point.x} y={point.y + (point.kind === 'file' ? 4 : 5)} textAnchor="middle" className={`node-label ${point.kind === 'file' ? 'node-label-file' : ''}`}>{label}</text>
                      {point.kind === 'file' && point.source_analyzed && <circle cx={point.x} cy={point.y - Math.max(5, point.radius * 0.05)} r={Math.max(3.5, point.radius * 0.25)} className="source-dot" />}
                      {point.kind === 'file' && point.risk_score >= 60 && <text x={point.x + point.radius + 10} y={point.y + 4} className="risk-mark">{point.risk_score}</text>}
                    </g>
                  )
                })}
              </svg>
            </div>
          </div>
          <div className="topology-legend">
            <span><i className="legend-core" /> core</span>
            <span><i className="legend-component" /> component</span>
            <span><i className="legend-file" /> file</span>
            <span><i className="legend-source" /> source inspected</span>
            <span><i className="legend-danger" /> critical signal</span>
          </div>
        </div>

        <aside className="topology-inspector">
          <div className="eyebrow">Node inspection</div>
          {selected ? (
            <>
              <div className="inspector-kind">{selected.kind}</div>
              <h3>{selected.path || selected.label}</h3>
              <div className="inspector-readouts">
                <Readout label="Risk" value={`${selected.risk_score}/100`} />
                <Readout label="Blast radius" value={`${selected.blast_radius}/100`} />
                <Readout label="Weight" value={formatBytes(selected.size_bytes)} />
                <Readout label="Severity" value={selected.severity} />
                <Readout label="Source" value={selected.source_analyzed ? 'inspected' : 'metadata'} />
                <Readout label="Evidence" value={String(selected.evidence_count)} />
              </div>
              <div className="divider" />
              <div className="eyebrow">Observed signals</div>
              <div className="signal-list">
                {(selected.issues.length ? selected.issues : ['No specific file-level issue attached to this node.']).map((issue) => (
                  <div key={issue} className="signal-line"><span />{issue}</div>
                ))}
              </div>
            </>
          ) : <p className="muted-copy">No topology evidence is available.</p>}
          <div className="topology-note">Use the zoom controls or normal scroll to inspect the larger canvas. Containment, import, entry and inferred flow links are visually separated. Blast radius remains a structural heuristic, not exploit probability.</div>
        </aside>
      </div>
    </section>
  )
}

function Readout({ label, value }: { label: string; value: string }) {
  return <div><span>{label}</span><strong>{value}</strong></div>
}

function formatBytes(value: number) {
  if (value < 1024) return `${value} B`
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`
  return `${(value / (1024 * 1024)).toFixed(1)} MB`
}
