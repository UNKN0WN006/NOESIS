import { classes, h, replace } from '../core/dom.js'
import { tuple } from '../core/store.js'
import { duration, repoName } from '../lib/format.js'
import { cancelScan, setCenter, startScan, store, type CenterTab } from '../state.js'
import { empty } from './common.js'
import { evidenceView } from './evidenceView.js'
import { graphView } from './graphView.js'
import { inspector } from './inspector.js'
import { leftPane } from './leftPane.js'
import { overlays } from './overlays.js'
import { compareView, impactView, outlineView, pathsView } from './panels.js'
import { treemapView } from './treemapView.js'

const TABS: [CenterTab, string][] = [
  ['graph', 'Dependency graph'], ['treemap', 'Treemap'], ['evidence', 'Evidence'], ['paths', 'Review paths'],
  ['impact', 'Impact'], ['outline', 'Outline'], ['compare', 'Compare'],
]
const GITHUB_URL = /^https:\/\/(www\.)?github\.com\/[A-Za-z0-9][A-Za-z0-9._-]*\/[A-Za-z0-9][A-Za-z0-9._-]*?(\.git)?\/?$/

function scanBar(): HTMLElement {
  const url = h('input', { class: 'field mono', id: 'repo-url', type: 'url', placeholder: 'https://github.com/owner/repository', 'aria-label': 'Repository URL', spellcheck: 'false', autocomplete: 'off' })
  const ref = h('input', { class: 'field mono field-ref', type: 'text', placeholder: 'default branch', 'aria-label': 'Branch, tag or commit (optional)', spellcheck: 'false', autocomplete: 'off' })
  const error = h('span', { class: 'scan-error', role: 'alert' })
  const submit = h('button', { class: 'button button-primary', type: 'submit' }, 'Scan')
  const cancel = h('button', { class: 'button button-quiet', type: 'button', onclick: () => void cancelScan() }, 'Cancel scan')
  const form = h('form', {
    class: 'scan-form', 'aria-label': 'Scan a repository',
    onsubmit: (event: Event) => {
      event.preventDefault()
      const value = url.value.trim()
      if (!GITHUB_URL.test(value)) {
        error.textContent = 'Enter a repository root such as https://github.com/owner/repository'
        url.setAttribute('aria-invalid', 'true')
        url.focus()
        return
      }
      url.removeAttribute('aria-invalid')
      error.textContent = ''
      void startScan(value, ref.value.trim() || null)
    },
  }, url, ref, submit, cancel, error)
  const demo = h('span', { class: 'demo-flag', hidden: true, title: 'Scans read a fixture repository bundled with the backend. GitHub is not contacted.' }, 'Demo mode: bundled fixture, not GitHub')
  store.watch(tuple((s) => s.scan.request, (s) => s.scan.status, (s) => s.config, (s) => s.scan.error), ([request, status, config, scanError]) => {
    const running = request === 'starting' || status === 'queued' || status === 'running'
    submit.disabled = running
    cancel.hidden = !running || request === 'starting'
    demo.hidden = !config?.demo_mode
    if (config?.demo_mode && !url.value) url.value = 'https://github.com/noesis-demo/inventory-service'
    if (request === 'error' && scanError) error.textContent = scanError
  })
  return h('header', { class: 'topbar' },
    h('div', { class: 'brand' }, h('span', { class: 'brand-mark', 'aria-hidden': 'true' }), h('span', { class: 'brand-name' }, 'NOESIS'), h('span', { class: 'brand-sub' }, 'workbench')),
    h('button', { class: 'button button-quiet pane-toggle', type: 'button', onclick: () => store.set((s) => ({ panes: { left: !s.panes.left, right: false } })) }, 'Files'),
    form, demo,
    h('button', { class: 'button button-quiet pane-toggle', type: 'button', onclick: () => store.set((s) => ({ panes: { left: false, right: !s.panes.right } })) }, 'Details'),
    h('button', { class: 'button button-quiet kbd-hint', type: 'button', onclick: () => store.set({ overlay: 'palette' }), title: 'Command palette' }, 'Commands ', h('kbd', null, 'Ctrl K')))
}

function startPanel(): HTMLElement {
  const panel = h('div', { class: 'start' })
  store.watch(tuple((s) => s.config, (s) => s.backendError, (s) => s.history), ([config, backendError, history]) => {
    if (backendError) return replace(panel, empty('Backend not reachable', `${backendError} Start it with python -m backend.main and reload.`))
    replace(panel,
      h('h1', null, 'Inspect a repository'),
      h('p', null, 'Paste a GitHub repository URL above. NOESIS reads the file tree, parses a budgeted set of source files, resolves imports into a module graph and records evidence with file and line. Nothing from the repository is executed.'),
      config?.demo_mode ? h('button', { class: 'button button-primary sample-launch', type: 'button', onclick: () => void startScan('https://github.com/noesis-demo/inventory-service', null) }, 'Open sample workspace') : null,
      config ? h('dl', { class: 'kv start-facts' },
        h('dt', null, 'Source budget'), h('dd', { class: 'num' }, `${config.source_budget.max_files} files, ${Math.round(config.source_budget.max_bytes / 1000)} KB per scan`),
        h('dt', null, 'GitHub token'), h('dd', null, config.demo_mode ? 'not used in demo mode' : config.github_token_configured ? 'configured' : 'not configured (60 requests per hour)'),
        h('dt', null, 'Analyser'), h('dd', null, config.bob_mode === 'local' ? 'local engine' : `local engine plus IBM Bob (${config.bob_mode})`),
        h('dt', null, 'Parse cache'), h('dd', { class: 'num' }, `${config.parse_cache.rows} entries`)) : null,
      history.length ? h('p', { class: 'muted' }, `${history.length} earlier scans are listed under History in the left pane.`) : null)
  })
  return panel
}

function progressPanel(): HTMLElement {
  const panel = h('div', { class: 'start' })
  store.watch((s) => s.scan, (scan) => {
    const failed = scan.status === 'failed' || scan.status === 'cancelled' || scan.request === 'error'
    replace(panel,
      h('h1', null, failed ? (scan.status === 'cancelled' ? 'Scan cancelled' : 'Scan failed') : scan.stage || 'Starting'),
      h('p', { class: 'mono muted' }, repoName(scan.repoUrl)),
      failed
        ? h('p', { class: 'error-text' }, scan.error ?? 'The scan stopped.')
        : h('div', { class: 'progress', role: 'progressbar', 'aria-valuemin': '0', 'aria-valuemax': '100', 'aria-valuenow': String(scan.progress), 'aria-label': 'Scan progress' }, h('span', { style: { width: `${scan.progress}%` } })),
      h('ol', { class: 'log', 'aria-live': 'polite' }, scan.logs.slice(-12).map((line) => h('li', { class: `log-${line.level}` },
        h('span', { class: 'mono muted' }, line.timestamp.slice(11, 19)), h('span', null, line.message)))))
  })
  return panel
}

function center(): HTMLElement {
  const tabBar = h('div', { class: 'tabs tabs-center', role: 'tablist', 'aria-label': 'Views' })
  const views: Record<CenterTab, HTMLElement> = {
    graph: graphView(), treemap: treemapView(), evidence: evidenceView(), paths: pathsView(),
    impact: impactView(), outline: outlineView(), compare: compareView(),
  }
  const start = startPanel()
  const progress = progressPanel()
  const stack = h('div', { class: 'center-stack' }, start, progress, ...Object.values(views).map((view) => h('div', { class: 'view', role: 'tabpanel' }, view)))
  store.watch(tuple((s) => s.center, (s) => s.result, (s) => s.scan.request, (s) => s.scan.status), ([active, result, request, status]) => {
    const scanning = request !== 'idle' || status === 'failed' || status === 'cancelled'
    const showProgress = !result || (scanning && status !== 'completed' && request !== 'loading-result' && store.get().scan.id !== result.session_id)
    start.hidden = Boolean(result) || scanning
    progress.hidden = !(scanning && showProgress)
    replace(tabBar, TABS.map(([id, label], index) => h('button', {
      class: classes('tab', id === active && 'is-active'), role: 'tab', 'aria-selected': String(id === active), disabled: !result,
      title: `${label} (${index + 1})`, onclick: () => setCenter(id),
    }, label)))
    const panels = [...stack.querySelectorAll<HTMLElement>(':scope > .view')]
    TABS.forEach(([id], index) => { panels[index].hidden = !result || id !== active || !progress.hidden })
  })
  return h('main', { class: 'pane pane-center', 'aria-label': 'Views' }, tabBar, stack)
}

function statusBar(): HTMLElement {
  const bar = h('footer', { class: 'statusbar', 'aria-label': 'Engine status' })
  const drawer = h('div', { class: 'activity', hidden: true, role: 'log', 'aria-label': 'Engine activity' })
  store.watch(tuple((s) => s.scan, (s) => s.result, (s) => s.activityOpen, (s) => s.backendError), ([scan, result, open, backendError]) => {
    const stats = scan.stats
    const cell = (label: string, value: string, extra = '') => h('span', { class: classes('status-cell', extra) }, h('span', { class: 'muted' }, label), ' ', h('span', { class: 'num' }, value))
    const state = backendError ? 'backend unreachable' : scan.request === 'polling' ? `${scan.stage} (${scan.progress}%)` : scan.request === 'error' ? 'request failed' : scan.status ?? 'idle'
    replace(bar,
      h('button', { class: 'status-toggle', type: 'button', 'aria-expanded': String(open), onclick: () => store.set({ activityOpen: !open }) }, open ? 'Hide activity' : 'Activity'),
      cell('State', state, scan.request === 'error' || backendError || scan.status === 'failed' ? 'is-bad' : scan.request === 'polling' ? 'is-busy' : ''),
      stats ? [
        cell('Files', `${stats.files_inspected}/${stats.files_selected} inspected`),
        cell('Cache', `${stats.cache_hits} hits`),
        cell('Parser fallbacks', String(stats.parse_failures), stats.parse_failures ? 'is-warn' : ''),
        cell('Fetch failures', String(stats.fetch_failures), stats.fetch_failures ? 'is-warn' : ''),
        cell('Requests', `${stats.requests}${stats.retries ? ` (${stats.retries} retried)` : ''}`),
        stats.rate_limit_remaining !== null ? cell('Rate limit left', String(stats.rate_limit_remaining)) : null,
        cell('Elapsed', duration(stats.elapsed_ms)),
      ] : null,
      result ? h('span', { class: 'status-cell status-right mono muted' }, result.demo ? 'demo fixture' : (result.commit_sha ?? '').slice(0, 10)) : null)
    drawer.hidden = !open
    if (open) {
      replace(drawer, scan.logs.length ? h('ol', { class: 'log' }, scan.logs.map((line) => h('li', { class: `log-${line.level}` },
        h('span', { class: 'mono muted' }, line.timestamp.slice(11, 23)), h('span', { class: `level level-${line.level}` }, line.level), h('span', null, line.message))))
        : h('p', { class: 'muted pad' }, 'No engine activity for this session.'))
      drawer.scrollTop = drawer.scrollHeight
    }
  })
  return h('div', { class: 'bottom' }, drawer, bar)
}

function resizer(side: 'left' | 'right'): HTMLElement {
  const handle = h('div', { class: `resizer resizer-${side}`, role: 'separator', 'aria-orientation': 'vertical', tabindex: '0', 'aria-label': `Resize ${side === 'left' ? 'repository' : 'inspector'} pane` })
  const variable = side === 'left' ? '--left' : '--right'
  const apply = (px: number) => {
    const clamped = Math.round(Math.min(560, Math.max(200, px)))
    document.documentElement.style.setProperty(variable, `${clamped}px`)
    try { localStorage.setItem(`noesis:${variable}`, String(clamped)) } catch { /* not persisted */ }
  }
  try { const saved = Number(localStorage.getItem(`noesis:${variable}`)); if (saved) apply(saved) } catch { /* default width */ }
  handle.addEventListener('pointerdown', (event) => {
    handle.setPointerCapture(event.pointerId)
    const move = (e: PointerEvent) => apply(side === 'left' ? e.clientX : window.innerWidth - e.clientX)
    const up = () => { handle.removeEventListener('pointermove', move); handle.removeEventListener('pointerup', up) }
    handle.addEventListener('pointermove', move)
    handle.addEventListener('pointerup', up)
  })
  handle.addEventListener('keydown', (event) => {
    const current = parseInt(getComputedStyle(document.documentElement).getPropertyValue(variable)) || 300
    const step = side === 'left' ? 16 : -16
    if (event.key === 'ArrowRight') apply(current + step)
    else if (event.key === 'ArrowLeft') apply(current - step)
    else return
    event.preventDefault()
  })
  return handle
}

export function shell(): HTMLElement {
  const workspace = h('div', { class: 'workspace' }, leftPane(), resizer('left'), center(), resizer('right'), inspector())
  store.watch((s) => s.panes, (panes) => {
    workspace.classList.toggle('no-left', !panes.left)
    workspace.classList.toggle('no-right', !panes.right)
  })
  return h('div', { class: 'app' }, scanBar(), workspace, statusBar(), overlays())
}
