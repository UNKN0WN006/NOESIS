import { h } from '../core/dom.js'
import { scrollIntoView, windowRange } from '../lib/virtual.js'

/** A scrolling list that keeps only the visible rows in the DOM. */
export class VirtualList {
  readonly element: HTMLElement
  private readonly spacer: HTMLElement
  private readonly rows: HTMLElement
  private count = 0
  private frame = 0

  constructor(
    private readonly rowHeight: number,
    private readonly renderRow: (index: number) => HTMLElement,
    attrs: Record<string, unknown> = {},
  ) {
    this.rows = h('div', { class: 'vlist-rows' })
    this.spacer = h('div', { class: 'vlist-spacer' }, this.rows)
    this.element = h('div', { class: 'vlist', ...attrs }, this.spacer)
    this.element.addEventListener('scroll', () => this.schedule(), { passive: true })
    new ResizeObserver(() => this.schedule()).observe(this.element)
  }

  setCount(count: number): void {
    this.count = count
    this.spacer.style.height = `${count * this.rowHeight}px`
    this.render()
  }

  refresh(): void {
    this.render()
  }

  reveal(index: number): void {
    if (index < 0) return
    const next = scrollIntoView(index, this.element.scrollTop, this.element.clientHeight, this.rowHeight)
    if (next !== this.element.scrollTop) this.element.scrollTop = next
    this.render()
  }

  private schedule(): void {
    if (this.frame) return
    this.frame = requestAnimationFrame(() => {
      this.frame = 0
      this.render()
    })
  }

  private render(): void {
    const view = windowRange(this.element.scrollTop, this.element.clientHeight || 600, this.rowHeight, this.count)
    this.rows.style.transform = `translateY(${view.offset}px)`
    const fragment = document.createDocumentFragment()
    for (let i = view.start; i < view.end; i++) {
      const row = this.renderRow(i)
      row.style.height = `${this.rowHeight}px`
      fragment.appendChild(row)
    }
    this.rows.replaceChildren(fragment)
  }
}
