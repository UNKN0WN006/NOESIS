import type { Severity } from '../api/types.js'
import { h } from '../core/dom.js'
import { band } from '../lib/format.js'

export const SEVERITY_LABEL: Record<Severity, string> = { critical: 'Critical', high: 'High', medium: 'Medium', low: 'Low' }

export function mark(severity: Severity, title?: string): HTMLElement {
  return h('span', { class: `mark mark-${severity}`, title: title ?? SEVERITY_LABEL[severity], 'aria-label': SEVERITY_LABEL[severity] })
}

export function scoreCell(score: number): HTMLElement {
  return h('span', { class: `num score score-${band(score)}`, title: 'Review priority 0–100' }, String(score))
}

export function empty(title: string, body?: string | Node, action?: Node): HTMLElement {
  return h('div', { class: 'empty' }, h('p', { class: 'empty-title' }, title), body ? h('div', { class: 'empty-body' }, body) : null, action ?? null)
}

export function header(title: string, ...right: (Node | string | null)[]): HTMLElement {
  return h('div', { class: 'pane-head' }, h('h2', null, title), h('div', { class: 'pane-head-right' }, ...right))
}

export function mono(text: string, className = ''): HTMLElement {
  return h('span', { class: `mono ${className}`.trim() }, text)
}

export function pathLink(path: string, onOpen: (path: string) => void, line?: number | null): HTMLElement {
  return h('button', { class: 'link mono', type: 'button', title: path, onclick: () => onOpen(path) }, line ? `${path}:${line}` : path)
}

export const ROLE_COLORS: Record<string, string> = {
  api: '#8FA8C2',
  auth: '#C9A26B',
  admin: '#C48A7E',
  database: '#9AB59A',
  external: '#A79BC4',
  ui: '#7FA9A3',
  config: '#B3A87F',
  tests: '#6F7A77',
  core: '#9AA39F',
}

export const LANGUAGE_COLORS: Record<string, string> = {
  Python: '#8FA8C2',
  TypeScript: '#7FA9A3',
  JavaScript: '#B3A87F',
  Go: '#9AB59A',
  Java: '#C48A7E',
  Rust: '#C9A26B',
  Ruby: '#B88282',
  PHP: '#A79BC4',
}

export function roleColor(role: string): string {
  return ROLE_COLORS[role] ?? ROLE_COLORS.core
}

export function languageColor(language: string | null): string {
  return (language && LANGUAGE_COLORS[language]) || '#5E6866'
}

export const SEVERITY_COLORS: Record<Severity, string> = {
  critical: '#B9564F',
  high: '#C78E5D',
  medium: '#B7A66E',
  low: '#6E7C78',
}
