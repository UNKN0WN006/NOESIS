// Screen geometry for the layered dependency graph. Layering and the order
// inside each layer come from the backend (longest-path layers + barycentre
// sweeps over the condensation); this module only maps them to coordinates
// and handles the camera.

import type { GraphNode } from '../api/types.js'

export const NODE_W = 176
export const NODE_H = 30
export const GAP_X = 24
export const GAP_Y = 88

export interface Positioned { node: GraphNode; x: number; y: number }
export interface Camera { x: number; y: number; scale: number }
export interface Bounds { minX: number; minY: number; maxX: number; maxY: number }

/** Importers on top, the modules they import below. Each layer is centred. */
export function positions(nodes: readonly GraphNode[], layers: number): Positioned[] {
  const counts = new Map<number, number>()
  for (const node of nodes) counts.set(node.layer, Math.max(counts.get(node.layer) ?? 0, node.order + 1))
  const top = Math.max(0, layers - 1)
  return nodes.map((node) => {
    const count = counts.get(node.layer) ?? 1
    return {
      node,
      x: (node.order - (count - 1) / 2) * (NODE_W + GAP_X),
      y: (top - node.layer) * (NODE_H + GAP_Y),
    }
  })
}

export function bounds(points: readonly { x: number; y: number }[]): Bounds {
  if (!points.length) return { minX: 0, minY: 0, maxX: 0, maxY: 0 }
  let minX = Infinity, minY = Infinity, maxX = -Infinity, maxY = -Infinity
  for (const p of points) {
    minX = Math.min(minX, p.x - NODE_W / 2)
    maxX = Math.max(maxX, p.x + NODE_W / 2)
    minY = Math.min(minY, p.y - NODE_H / 2)
    maxY = Math.max(maxY, p.y + NODE_H / 2)
  }
  return { minX, minY, maxX, maxY }
}

export const MIN_SCALE = 0.001
export const MAX_SCALE = 3

export function clampScale(scale: number): number {
  return Math.min(MAX_SCALE, Math.max(MIN_SCALE, scale))
}

/** Camera that shows `b` inside a viewport of w × h with a margin. */
export function fit(b: Bounds, w: number, h: number, margin = 22): Camera {
  const width = Math.max(1, b.maxX - b.minX)
  const height = Math.max(1, b.maxY - b.minY)
  const scale = clampScale(Math.min(Math.max(1, w - margin * 2) / width, Math.max(1, h - margin * 2) / height, 1.6))
  return { scale, x: (b.minX + b.maxX) / 2 - w / 2 / scale, y: (b.minY + b.maxY) / 2 - h / 2 / scale }
}

export function toScreen(camera: Camera, x: number, y: number): [number, number] {
  return [(x - camera.x) * camera.scale, (y - camera.y) * camera.scale]
}

export function toWorld(camera: Camera, sx: number, sy: number): [number, number] {
  return [sx / camera.scale + camera.x, sy / camera.scale + camera.y]
}

/** Zoom by `factor` keeping the world point under (sx, sy) fixed. */
export function zoomAt(camera: Camera, sx: number, sy: number, factor: number): Camera {
  const scale = clampScale(camera.scale * factor)
  const [wx, wy] = toWorld(camera, sx, sy)
  return { scale, x: wx - sx / scale, y: wy - sy / scale }
}

export function hit(points: readonly Positioned[], wx: number, wy: number): Positioned | null {
  // Linear scan: clicks are rare and n is bounded by the inspection budget.
  for (let i = points.length - 1; i >= 0; i--) {
    const p = points[i]
    if (Math.abs(wx - p.x) <= NODE_W / 2 && Math.abs(wy - p.y) <= NODE_H / 2) return p
  }
  return null
}

/** Keyboard navigation: nearest node in a direction. */
export function neighbour(points: readonly Positioned[], from: Positioned, direction: 'up' | 'down' | 'left' | 'right'): Positioned | null {
  let best: Positioned | null = null
  let bestScore = Infinity
  for (const p of points) {
    if (p === from) continue
    const dx = p.x - from.x
    const dy = p.y - from.y
    const ok = direction === 'up' ? dy < 0 : direction === 'down' ? dy > 0 : direction === 'left' ? dx < 0 && dy === 0 : dx > 0 && dy === 0
    if (!ok) continue
    // Prefer the adjacent layer, then horizontal proximity.
    const score = direction === 'up' || direction === 'down' ? Math.abs(dy) * 10 + Math.abs(dx) : Math.abs(dx)
    if (score < bestScore) {
      bestScore = score
      best = p
    }
  }
  return best
}
