// Squarified treemap (Bruls, Huizing & van Wijk, 2000).
//
// Invariant: within one call, every output rectangle's area equals
// value / total * container area (floating point, before any pixel
// rounding). Nested layout passes each directory exactly the area its bytes
// earn and adds no padding, so proportionality holds across the whole tree;
// directory borders are drawn over the leaves, not carved out of them.

export interface Rect { x: number; y: number; w: number; h: number }
export interface Placed<T> { rect: Rect; item: T }

/** Worst aspect ratio in a row laid along a side of length `side`. */
function worst(sum: number, min: number, max: number, side: number): number {
  const s2 = sum * sum
  const w2 = side * side
  return Math.max((w2 * max) / s2, s2 / (w2 * min))
}

export function squarify<T>(items: readonly { value: number; item: T }[], container: Rect): Placed<T>[] {
  const positive = items
    .map((entry, index) => ({ ...entry, index }))
    .filter((entry) => entry.value > 0 && Number.isFinite(entry.value))
    // Stable: equal values keep input order.
    .sort((a, b) => b.value - a.value || a.index - b.index)
  const total = positive.reduce((sum, entry) => sum + entry.value, 0)
  const out: Placed<T>[] = []
  if (!positive.length || container.w <= 0 || container.h <= 0) return out

  const scale = (container.w * container.h) / total
  const areas = positive.map((entry) => entry.value * scale)
  let rect = { ...container }
  let start = 0

  while (start < areas.length) {
    const side = Math.min(rect.w, rect.h)
    let end = start + 1
    let sum = areas[start]
    let min = sum
    let max = sum
    let current = worst(sum, min, max, side)
    // Grow the row while the worst aspect ratio improves.
    while (end < areas.length) {
      const area = areas[end]
      const next = worst(sum + area, Math.min(min, area), Math.max(max, area), side)
      if (next > current) break
      sum += area
      min = Math.min(min, area)
      max = Math.max(max, area)
      current = next
      end += 1
    }
    const last = end === areas.length
    if (rect.w >= rect.h) {
      // Column on the left edge.
      const width = last ? rect.w : sum / rect.h
      let y = rect.y
      for (let i = start; i < end; i++) {
        const height = i === end - 1 ? rect.y + rect.h - y : areas[i] / width
        out.push({ rect: { x: rect.x, y, w: width, h: height }, item: positive[i].item })
        y += height
      }
      rect = { x: rect.x + width, y: rect.y, w: rect.w - width, h: rect.h }
    } else {
      // Row on the top edge.
      const height = last ? rect.h : sum / rect.w
      let x = rect.x
      for (let i = start; i < end; i++) {
        const width = i === end - 1 ? rect.x + rect.w - x : areas[i] / height
        out.push({ rect: { x, y: rect.y, w: width, h: height }, item: positive[i].item })
        x += width
      }
      rect = { x: rect.x, y: rect.y + height, w: rect.w, h: rect.h - height }
    }
    start = end
  }
  return out
}

export interface TreeNode<T> {
  size: number
  children?: TreeNode<T>[]
  data: T
}

export interface Tile<T> { rect: Rect; data: T; depth: number; leaf: boolean }

/** Lay out a hierarchy. Directories get the union of their children's area. */
export function layoutHierarchy<T>(root: TreeNode<T>, container: Rect, maxDepth = Infinity): Tile<T>[] {
  const tiles: Tile<T>[] = []
  const visit = (node: TreeNode<T>, rect: Rect, depth: number) => {
    const leaf = !node.children || node.children.length === 0 || depth >= maxDepth
    tiles.push({ rect, data: node.data, depth, leaf })
    if (leaf) return
    for (const placed of squarify(node.children!.map((child) => ({ value: child.size, item: child })), rect)) {
      visit(placed.item, placed.rect, depth + 1)
    }
  }
  if (root.size > 0) visit(root, container, 0)
  return tiles
}
