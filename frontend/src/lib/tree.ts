import type { RepoFile } from '../api/types.js'

export interface FileNode { kind: 'file'; name: string; path: string; file: RepoFile }
export interface DirNode {
  kind: 'dir'
  name: string
  path: string
  children: (DirNode | FileNode)[]
  size: number
  files: number
  sourceFiles: number
  inspected: number
  evidence: number
}
export type Node = DirNode | FileNode
export interface Row { node: Node; depth: number }

function dir(name: string, path: string): DirNode {
  return { kind: 'dir', name, path, children: [], size: 0, files: 0, sourceFiles: 0, inspected: 0, evidence: 0 }
}

/** O(n · depth). Children sorted: directories first, then by name. */
export function buildTree(files: readonly RepoFile[]): DirNode {
  const root = dir('', '')
  const directories = new Map<string, DirNode>([['', root]])
  for (const file of files) {
    const parts = file.path.split('/')
    let parent = root
    for (let i = 0; i < parts.length - 1; i++) {
      const path = parts.slice(0, i + 1).join('/')
      let next = directories.get(path)
      if (!next) {
        next = dir(parts[i], path)
        directories.set(path, next)
        parent.children.push(next)
      }
      parent = next
    }
    parent.children.push({ kind: 'file', name: parts[parts.length - 1], path: file.path, file })
  }
  const finish = (node: DirNode) => {
    for (const child of node.children) {
      if (child.kind === 'dir') {
        finish(child)
        node.size += child.size
        node.files += child.files
        node.sourceFiles += child.sourceFiles
        node.inspected += child.inspected
        node.evidence += child.evidence
      } else {
        node.size += child.file.size
        node.files += 1
        node.sourceFiles += child.file.source ? 1 : 0
        node.inspected += child.file.inspected ? 1 : 0
        node.evidence += child.file.evidence
      }
    }
    node.children.sort((a, b) => (a.kind === b.kind ? (a.name < b.name ? -1 : a.name > b.name ? 1 : 0) : a.kind === 'dir' ? -1 : 1))
  }
  finish(root)
  return root
}

/** Visible rows for the tree view. With a filter, matching files are shown
 *  with all their ancestors expanded, whatever `expanded` says. */
export function flatten(root: DirNode, expanded: ReadonlySet<string>, filter = ''): Row[] {
  const rows: Row[] = []
  const needle = filter.trim().toLowerCase()
  const matches = (node: Node): boolean =>
    node.kind === 'file' ? node.path.toLowerCase().includes(needle) : node.children.some(matches)
  const walk = (node: DirNode, depth: number) => {
    for (const child of node.children) {
      if (needle && !matches(child)) continue
      rows.push({ node: child, depth })
      if (child.kind === 'dir' && (needle || expanded.has(child.path))) walk(child, depth + 1)
    }
  }
  walk(root, 0)
  return rows
}

export function ancestors(path: string): string[] {
  const parts = path.split('/')
  return parts.slice(0, -1).map((_, i) => parts.slice(0, i + 1).join('/'))
}
