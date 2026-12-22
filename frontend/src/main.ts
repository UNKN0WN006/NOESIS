import { loadConfig, refreshHistory, routeFromHash, setCenter, store, type CenterTab } from './state.js'
import { shell } from './views/shell.js'

const TAB_KEYS: Record<string, CenterTab> = { '1': 'graph', '2': 'treemap', '3': 'evidence', '4': 'paths', '5': 'impact', '6': 'outline', '7': 'compare' }

function typing(target: EventTarget | null): boolean {
  return target instanceof HTMLElement && (target.matches('input, textarea, select') || target.isContentEditable)
}

function shortcuts(event: KeyboardEvent): void {
  if ((event.ctrlKey || event.metaKey) && event.key.toLowerCase() === 'k') {
    store.set((s) => ({ overlay: s.overlay === 'palette' ? null : 'palette' }))
    event.preventDefault()
    return
  }
  if (event.key === 'Escape' && store.get().overlay) {
    store.set({ overlay: null })
    event.preventDefault()
    return
  }
  if (typing(event.target) || event.ctrlKey || event.metaKey || event.altKey || store.get().overlay) return
  if (TAB_KEYS[event.key] && store.get().result) setCenter(TAB_KEYS[event.key])
  else if (event.key === '/') { store.set({ left: 'search', panes: { ...store.get().panes, left: true } }); requestAnimationFrame(() => document.querySelector<HTMLInputElement>('.left-search input')?.focus()) }
  else if (event.key === 'n') document.querySelector<HTMLInputElement>('#repo-url')?.focus()
  else if (event.key === 'l') store.set((s) => ({ activityOpen: !s.activityOpen }))
  else if (event.key === '[') store.set((s) => ({ panes: { ...s.panes, left: !s.panes.left } }))
  else if (event.key === ']') store.set((s) => ({ panes: { ...s.panes, right: !s.panes.right } }))
  else return
  event.preventDefault()
}

// On narrow screens both side panes are drawers and start closed.
if (window.matchMedia('(max-width: 860px)').matches) store.set({ panes: { left: false, right: false } })

const root = document.getElementById('app')!
root.replaceChildren(shell())
document.addEventListener('keydown', shortcuts)
window.addEventListener('hashchange', routeFromHash)
void loadConfig()
void refreshHistory()
routeFromHash()
