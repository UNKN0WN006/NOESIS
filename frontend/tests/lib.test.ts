import assert from 'node:assert/strict'
import { test } from 'node:test'

import type { GraphNode, RepoFile } from '../src/api/types.js'
import { bytes, duration, band } from '../src/lib/format.js'
import { fit, hit, neighbour, positions, toScreen, toWorld, zoomAt } from '../src/lib/graphLayout.js'
import { layoutHierarchy, squarify, type Rect, type TreeNode } from '../src/lib/squarify.js'
import { ancestors, buildTree, flatten } from '../src/lib/tree.js'
import { scrollIntoView, windowRange } from '../src/lib/virtual.js'

const area = (r: Rect) => r.w * r.h
const EPS = 1e-6

function overlaps(a: Rect, b: Rect): boolean {
  return a.x + EPS < b.x + b.w && b.x + EPS < a.x + a.w && a.y + EPS < b.y + b.h && b.y + EPS < a.y + a.h
}

function seeded(seed: number) {
  let s = seed >>> 0
  return () => ((s = (s * 1664525 + 1013904223) >>> 0) / 2 ** 32)
}

test('squarify: area is proportional to value', () => {
  const container = { x: 0, y: 0, w: 640, h: 400 }
  const values = [500, 300, 120, 80, 40, 20, 10, 5, 1]
  const placed = squarify(values.map((value, i) => ({ value, item: i })), container)
  const total = values.reduce((a, b) => a + b, 0)
  assert.equal(placed.length, values.length)
  for (const { rect, item } of placed) {
    const expected = (values[item] / total) * area(container)
    assert.ok(Math.abs(area(rect) - expected) / expected < 1e-9, `item ${item}: ${area(rect)} vs ${expected}`)
  }
})

test('squarify: tiles stay inside the container, do not overlap and cover it', () => {
  const random = seeded(0xc0ffee)
  for (let round = 0; round < 50; round++) {
    const container = { x: 10, y: 20, w: 100 + random() * 900, h: 50 + random() * 600 }
    const values = Array.from({ length: 1 + Math.floor(random() * 60) }, () => random() ** 3 * 10_000 + 0.01)
    const placed = squarify(values.map((value, i) => ({ value, item: i })), container)
    const covered = placed.reduce((sum, p) => sum + area(p.rect), 0)
    assert.ok(Math.abs(covered - area(container)) < 1e-6 * area(container))
    for (const { rect } of placed) {
      assert.ok(rect.w >= -EPS && rect.h >= -EPS)
      assert.ok(rect.x >= container.x - EPS && rect.y >= container.y - EPS)
      assert.ok(rect.x + rect.w <= container.x + container.w + 1e-6 && rect.y + rect.h <= container.y + container.h + 1e-6)
    }
    for (let i = 0; i < placed.length; i++) for (let j = i + 1; j < placed.length; j++) assert.ok(!overlaps(placed[i].rect, placed[j].rect))
  }
})

test('squarify: zero, negative and non-finite values get no area', () => {
  const placed = squarify([{ value: 0, item: 'zero' }, { value: -3, item: 'neg' }, { value: NaN, item: 'nan' }, { value: 4, item: 'a' }], { x: 0, y: 0, w: 10, h: 10 })
  assert.deepEqual(placed.map((p) => p.item), ['a'])
  assert.equal(area(placed[0].rect), 100)
  assert.deepEqual(squarify([], { x: 0, y: 0, w: 10, h: 10 }), [])
  assert.deepEqual(squarify([{ value: 1, item: 1 }], { x: 0, y: 0, w: 0, h: 10 }), [])
})

test('squarify: highly uneven distributions keep proportions', () => {
  const values = [1e9, 1, 1, 1]
  const container = { x: 0, y: 0, w: 1000, h: 1000 }
  const placed = squarify(values.map((value, i) => ({ value, item: i })), container)
  const total = values.reduce((a, b) => a + b, 0)
  for (const { rect, item } of placed) {
    const expected = (values[item] / total) * area(container)
    assert.ok(Math.abs(area(rect) - expected) <= Math.max(1e-9 * area(container), 1e-6))
  }
})

test('squarify: aspect ratios are better than a slice layout', () => {
  const values = Array.from({ length: 40 }, (_, i) => 40 - i)
  const placed = squarify(values.map((value, i) => ({ value, item: i })), { x: 0, y: 0, w: 800, h: 500 })
  const worst = Math.max(...placed.map(({ rect }) => Math.max(rect.w / rect.h, rect.h / rect.w)))
  assert.ok(worst < 4, `worst aspect ${worst}`)
})

test('layoutHierarchy: nested directories remain proportional across the tree', () => {
  const leaf = (size: number, name: string): TreeNode<string> => ({ size, data: name })
  const root: TreeNode<string> = {
    size: 0, data: 'root', children: [
      { size: 0, data: 'src', children: [leaf(400, 'a'), leaf(100, 'b'), { size: 0, data: 'deep', children: [leaf(50, 'c'), leaf(0, 'empty')] }] },
      leaf(450, 'd'),
    ],
  }
  const sum = (node: TreeNode<string>): number => (node.children ? (node.size = node.children.reduce((s, c) => s + sum(c), 0)) : node.size)
  sum(root)
  const container = { x: 0, y: 0, w: 300, h: 200 }
  const tiles = layoutHierarchy(root, container)
  const leaves = tiles.filter((t) => t.leaf)
  assert.deepEqual(leaves.map((t) => t.data).sort(), ['a', 'b', 'c', 'd'])
  for (const t of leaves) {
    const size = { a: 400, b: 100, c: 50, d: 450 }[t.data as 'a']
    assert.ok(Math.abs(area(t.rect) - (size / 1000) * area(container)) < 1e-6)
  }
  assert.deepEqual(layoutHierarchy({ size: 0, data: 'x' }, container), [])
})

const file = (path: string, size = 10, extra: Partial<RepoFile> = {}): RepoFile => ({
  path, size, sha: null, language: 'Python', role: 'core', source: true, inspected: false, evidence: 0, risk: 0, ...extra,
})

test('tree: build, aggregate and flatten with expansion and filter', () => {
  const root = buildTree([file('src/b.py', 5, { inspected: true, evidence: 2 }), file('src/a/x.py', 7), file('README.md', 3, { source: false }), file('src/a/y.py', 1)])
  assert.equal(root.size, 16)
  assert.equal(root.files, 4)
  const src = root.children[0]
  assert.equal(src.kind, 'dir')
  if (src.kind === 'dir') {
    assert.equal(src.inspected, 1)
    assert.equal(src.evidence, 2)
    assert.deepEqual(src.children.map((c) => c.name), ['a', 'b.py'])
  }
  assert.deepEqual(flatten(root, new Set()).map((r) => r.node.path), ['src', 'README.md'])
  assert.deepEqual(flatten(root, new Set(['src'])).map((r) => r.node.path), ['src', 'src/a', 'src/b.py', 'README.md'])
  assert.deepEqual(flatten(root, new Set(), 'y.py').map((r) => [r.node.path, r.depth]), [['src', 0], ['src/a', 1], ['src/a/y.py', 2]])
  assert.deepEqual(ancestors('a/b/c.py'), ['a', 'a/b'])
})

test('virtual window', () => {
  assert.deepEqual(windowRange(0, 100, 20, 0), { start: 0, end: 0, offset: 0, total: 0 })
  const w = windowRange(2000, 200, 20, 50_000, 5)
  assert.equal(w.start, 95)
  assert.equal(w.end, 100 + 11 + 5)
  assert.equal(w.offset, 95 * 20)
  assert.equal(w.total, 1_000_000)
  assert.ok(windowRange(1e9, 200, 20, 10).end <= 10)
  assert.equal(scrollIntoView(3, 200, 100, 20), 60)
  assert.equal(scrollIntoView(20, 200, 100, 20), 320)
  assert.equal(scrollIntoView(12, 200, 100, 20), 200)
})

const gnode = (id: string, layer: number, order: number): GraphNode => ({
  id, layer, order, language: 'Python', role: 'core', inspected: true, scc: -1, in_degree: 0, out_degree: 0, dependents: 0, evidence: 0, risk: 0,
})

test('graph layout: layers stack top-down and the camera round-trips', () => {
  const points = positions([gnode('top', 1, 0), gnode('a', 0, 0), gnode('b', 0, 1)], 2)
  const [top, a, b] = points
  assert.ok(top.y < a.y && a.y === b.y && a.x < b.x && top.x === 0)
  const camera = fit({ minX: -100, minY: -50, maxX: 100, maxY: 50 }, 800, 600)
  const [sx, sy] = toScreen(camera, 10, 20)
  const [wx, wy] = toWorld(camera, sx, sy)
  assert.ok(Math.abs(wx - 10) < 1e-9 && Math.abs(wy - 20) < 1e-9)
  const zoomed = zoomAt(camera, 400, 300, 2)
  const before = toWorld(camera, 400, 300)
  const after = toWorld(zoomed, 400, 300)
  assert.ok(Math.abs(before[0] - after[0]) < 1e-9 && Math.abs(before[1] - after[1]) < 1e-9)
  assert.equal(hit(points, top.x + 5, top.y)?.node.id, 'top')
  assert.equal(hit(points, 10_000, 0), null)
  assert.equal(neighbour(points, top, 'down')?.node.id, 'a')
  assert.equal(neighbour(points, a, 'right')?.node.id, 'b')
  assert.equal(neighbour(points, a, 'up')?.node.id, 'top')
  assert.equal(neighbour(points, top, 'up'), null)
})

test('format helpers', () => {
  assert.equal(bytes(512), '512 B')
  assert.equal(bytes(2048), '2.0 KB')
  assert.equal(bytes(3 * 1024 * 1024), '3.0 MB')
  assert.equal(duration(950), '950 ms')
  assert.equal(duration(0.42), '0.4 ms')
  assert.equal(duration(1500), '1.5 s')
  assert.equal(band(80), 'critical')
  assert.equal(band(39), 'low')
})
