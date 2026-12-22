// Observable state with selector subscriptions. A subscriber runs only when
// the value its selector returns changes by identity, so a view that watches
// `selectedPath` is not re-rendered when the log grows.

export type Listener<T> = (value: T) => void

export class Store<S extends object> {
  private state: S
  private subscribers = new Set<{ select: (s: S) => unknown; last: unknown; listener: Listener<unknown> }>()

  constructor(initial: S) {
    this.state = initial
  }

  get(): S {
    return this.state
  }

  set(patch: Partial<S> | ((s: S) => Partial<S>)): void {
    const next = typeof patch === 'function' ? patch(this.state) : patch
    this.state = { ...this.state, ...next }
    for (const subscriber of [...this.subscribers]) {
      const value = subscriber.select(this.state)
      if (!Object.is(value, subscriber.last)) {
        subscriber.last = value
        subscriber.listener(value)
      }
    }
  }

  watch<T>(select: (s: S) => T, listener: Listener<T>, immediate = true): () => void {
    const entry = { select, last: select(this.state) as unknown, listener: listener as Listener<unknown> }
    this.subscribers.add(entry)
    if (immediate) listener(entry.last as T)
    return () => this.subscribers.delete(entry)
  }
}

/** Combine several selected values into one tuple that changes when any does. */
export function tuple<S, T extends unknown[]>(...selectors: { [K in keyof T]: (s: S) => T[K] }): (s: S) => T {
  let last: T | null = null
  return (s: S) => {
    const next = selectors.map((select) => select(s)) as T
    if (last && next.every((value, i) => Object.is(value, last![i]))) return last
    last = next
    return next
  }
}
