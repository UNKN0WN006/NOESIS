"""Frontend rendering benchmarks in headless Chromium (Playwright).

    python -m benchmarks.run_frontend [--out benchmarks/results/frontend.json]

Reports are produced by the real pipeline over synthetic fixture
repositories, then served to the built workbench through mocked API routes.
Headless Chromium renders on the CPU, so absolute frame times are pessimistic
compared with a desktop browser using the GPU; relative comparisons hold.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import json
import statistics
import threading
import time
from pathlib import Path

from playwright.sync_api import sync_playwright

from .run_backend import machine
from .synthetic import python_repository

DIST = Path(__file__).resolve().parents[1] / 'frontend' / 'dist'


def build_result(modules: int, filler_files: int) -> dict:
    from backend.config import Settings, SourceBudget
    from backend.ingestion.fixture import FixtureRepo, FixtureTransport
    from backend.persistence.store import Store
    from backend.pipeline import ScanContext, run_scan

    files = {k: v.encode() for k, v in python_repository(modules).items()}
    for i in range(filler_files):
        files[f'data/shard{i // 500:03d}/record{i:06d}.json'] = b'{"v": %d}\n' % i * (1 + i % 7)
    transport = FixtureTransport(api_base='https://api.github.test', repos={('bench', 'repo'): FixtureRepo(refs={'main': files})})
    settings = Settings(github_api='https://api.github.test', max_tree_entries=1_000_000,
                        source_budget=SourceBudget(max_files=modules, max_bytes=100_000_000, max_file_bytes=200_000))
    store = Store(':memory:')
    store.create_scan('bench', 'https://github.com/bench/repo', None, False)
    ctx = ScanContext('bench', 'bench', 'repo', 'https://github.com/bench/repo', None, settings, store, transport, threading.Event(), sleep=lambda s: None)
    return run_scan(ctx).to_wire()


def serve(directory: Path) -> tuple[str, http.server.ThreadingHTTPServer]:
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(directory))
    handler.func.log_message = lambda *a, **k: None  # silence request logging
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{server.server_address[1]}', server


def open_report(page, base: str, result: dict) -> float:
    body = json.dumps(result)
    progress = json.dumps({'session_id': '0000beef-0000-4000-8000-000000000000', 'repo_url': result['repo_url'], 'status': 'completed', 'progress': 100, 'stage': 'Complete',
                           'log_lines': [], 'error': None, 'demo': False,
                           'stats': {'files_total': 0, 'files_selected': 0, 'files_inspected': 0, 'cache_hits': 0, 'parse_failures': 0,
                                     'fetch_failures': 0, 'requests': 0, 'retries': 0, 'rate_limit_remaining': None, 'elapsed_ms': 0}})
    page.route('**/api/config', lambda r: r.fulfill(status=200, content_type='application/json', body=json.dumps(
        {'demo_mode': False, 'bob_mode': 'local', 'github_token_configured': True, 'version': 'bench',
         'source_budget': {'max_files': 1, 'max_bytes': 1, 'max_file_bytes': 1}, 'parse_cache': {'rows': 0, 'bytes': 0}})))
    page.route('**/api/scans?*', lambda r: r.fulfill(status=200, content_type='application/json', body='{"items": []}'))
    page.route('**/api/analyze/0000beef-0000-4000-8000-000000000000/progress', lambda r: r.fulfill(status=200, content_type='application/json', body=progress))
    page.route('**/api/analyze/0000beef-0000-4000-8000-000000000000/result', lambda r: r.fulfill(status=200, content_type='application/json', body=body))
    started = time.perf_counter()
    page.goto(f'{base}/#/scan/0000beef-0000-4000-8000-000000000000')
    page.wait_for_selector('.tree-row', timeout=60_000)
    page.wait_for_function('document.querySelector(".graph-canvas")?.dataset.drawMs !== undefined', timeout=60_000)
    return (time.perf_counter() - started) * 1000


def graph_frames(page, samples: int = 25) -> list[float]:
    canvas = page.locator('.graph-canvas')
    box = canvas.bounding_box()
    times = []
    for i in range(samples):
        page.mouse.move(box['x'] + box['width'] / 2, box['y'] + box['height'] / 2)
        page.mouse.wheel(0, -60 if i % 2 else 60)
        page.wait_for_timeout(30)
        times.append(float(canvas.get_attribute('data-draw-ms')))
    return times


SVG_PROBE = """([nodes, edges]) => {
  const ns = 'http://www.w3.org/2000/svg'
  const svg = document.createElementNS(ns, 'svg')
  svg.setAttribute('width', '1200'); svg.setAttribute('height', '800')
  svg.style.position = 'fixed'; svg.style.left = '0'; svg.style.top = '0'
  const g = document.createElementNS(ns, 'g')
  svg.appendChild(g)
  const t0 = performance.now()
  const pos = new Map()
  nodes.forEach((n, i) => {
    const x = (n.order - 20) * 196, y = (20 - n.layer) * 100
    pos.set(n.id, [x, y])
    const r = document.createElementNS(ns, 'rect')
    r.setAttribute('x', x - 84); r.setAttribute('y', y - 13); r.setAttribute('width', 168); r.setAttribute('height', 26)
    r.setAttribute('fill', '#1c2022'); r.setAttribute('stroke', '#3e4749'); g.appendChild(r)
    const t = document.createElementNS(ns, 'text'); t.setAttribute('x', x - 76); t.setAttribute('y', y + 4); t.textContent = n.id.split('/').pop(); g.appendChild(t)
  })
  edges.forEach((e) => {
    const [sx, sy] = pos.get(e.source), [tx, ty] = pos.get(e.target)
    const p = document.createElementNS(ns, 'path')
    p.setAttribute('d', `M${sx},${sy} C${sx},${(sy+ty)/2} ${tx},${(sy+ty)/2} ${tx},${ty}`)
    p.setAttribute('stroke', '#66726f'); p.setAttribute('fill', 'none'); g.appendChild(p)
  })
  document.body.appendChild(svg)
  svg.getBoundingClientRect()
  const build = performance.now() - t0
  return new Promise((resolve) => {
    const frames = []
    let k = 0
    const step = (ts) => {
      const t1 = performance.now()
      g.setAttribute('transform', `translate(${k * 3}, 0) scale(${1 + (k % 2) * 0.05})`)
      g.getBoundingClientRect()
      frames.push(performance.now() - t1)
      if (++k < 25) requestAnimationFrame(step); else { svg.remove(); resolve({ build, frames }) }
    }
    requestAnimationFrame(step)
  })
}"""

NAIVE_TREE_PROBE = """(paths) => {
  const host = document.createElement('div')
  host.style.cssText = 'position:fixed;left:0;top:0;width:300px;height:600px;overflow:auto'
  document.body.appendChild(host)
  const t0 = performance.now()
  const frag = document.createDocumentFragment()
  for (const p of paths) {
    const row = document.createElement('div'); row.className = 'tree-row'; row.style.height = '24px'
    const name = document.createElement('span'); name.className = 'tree-name mono'; name.textContent = p
    row.appendChild(name); frag.appendChild(row)
  }
  host.appendChild(frag)
  host.getBoundingClientRect(); host.scrollTop = 10000; host.getBoundingClientRect()
  const ms = performance.now() - t0
  const count = host.querySelectorAll('*').length
  host.remove()
  return { ms, count }
}"""

VIRTUAL_TREE_PROBE = """() => {
  const list = document.querySelector('[role=tree]')
  const t0 = performance.now()
  list.scrollTop = 10000
  list.dispatchEvent(new Event('scroll'))
  return new Promise((resolve) => requestAnimationFrame(() => {
    list.getBoundingClientRect()
    resolve({ ms: performance.now() - t0, count: list.querySelectorAll('*').length })
  }))
}"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument('--out', default='benchmarks/results/frontend.json')
    args = parser.parse_args()
    if not (DIST / 'index.html').exists():
        raise SystemExit('Build the frontend first: cd frontend && npm run build')
    base, server = serve(DIST)
    report = {'machine': machine(), 'browser': None, 'graph': [], 'tree': None}
    with sync_playwright() as p:
        browser = p.chromium.launch()
        report['browser'] = f'Chromium {browser.version} (headless)'
        for modules in (200, 1000, 3000):
            print(f'building report with {modules} modules ...', flush=True)
            result = build_result(modules, 0)
            page = browser.new_page(viewport={'width': 1440, 'height': 900})
            load_ms = open_report(page, base, result)
            frames = graph_frames(page)
            svg = page.evaluate(SVG_PROBE, [result['graph']['nodes'], result['graph']['edges']])
            entry = {
                'modules': len(result['graph']['nodes']), 'edges': len(result['graph']['edges']),
                'report_bytes': len(json.dumps(result)), 'open_report_ms': round(load_ms),
                'canvas_frame_median_ms': round(statistics.median(frames), 2), 'canvas_frame_max_ms': round(max(frames), 2),
                'svg_build_ms': round(svg['build'], 1), 'svg_pan_frame_median_ms': round(statistics.median(svg['frames']), 2),
            }
            report['graph'].append(entry)
            print(json.dumps(entry), flush=True)
            page.close()
        print('building report with 50,000 files ...', flush=True)
        result = build_result(200, 49_800)
        page = browser.new_page(viewport={'width': 1440, 'height': 900})
        load_ms = open_report(page, base, result)
        page.click('.tree-row:has-text("data")')
        virtual = page.evaluate(VIRTUAL_TREE_PROBE)
        naive = page.evaluate(NAIVE_TREE_PROBE, [f['path'] for f in result['files']])
        report['tree'] = {
            'files': len(result['files']), 'report_bytes': len(json.dumps(result)), 'open_report_ms': round(load_ms),
            'virtual_scroll_ms': round(virtual['ms'], 2), 'virtual_dom_elements': virtual['count'],
            'naive_render_ms': round(naive['ms'], 1), 'naive_dom_elements': naive['count'],
        }
        print(json.dumps(report['tree']), flush=True)
        browser.close()
    server.shutdown()
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    Path(args.out).write_text(json.dumps(report, indent=2) + '\n')
    print(f'wrote {args.out}')


if __name__ == '__main__':
    main()
