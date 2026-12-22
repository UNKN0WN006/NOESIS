// Fixed-height windowing. With 50,000 rows, rendering only the visible
// slice keeps the DOM at a few dozen elements (BENCHMARKS.md has numbers).

export interface Window { start: number; end: number; offset: number; total: number }

export function windowRange(scrollTop: number, viewport: number, rowHeight: number, count: number, overscan = 6): Window {
  const total = count * rowHeight
  if (count === 0 || rowHeight <= 0) return { start: 0, end: 0, offset: 0, total: 0 }
  const first = Math.floor(Math.max(0, scrollTop) / rowHeight)
  const visible = Math.ceil(Math.max(0, viewport) / rowHeight) + 1
  const start = Math.max(0, Math.min(count - 1, first - overscan))
  const end = Math.min(count, first + visible + overscan)
  return { start, end, offset: start * rowHeight, total }
}

/** scrollTop that brings row `index` into view with minimal movement. */
export function scrollIntoView(index: number, scrollTop: number, viewport: number, rowHeight: number): number {
  const top = index * rowHeight
  if (top < scrollTop) return top
  if (top + rowHeight > scrollTop + viewport) return top + rowHeight - viewport
  return scrollTop
}
