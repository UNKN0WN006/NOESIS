"""Browser tests for the workbench against a live backend in demo mode.

Requires Playwright with Chromium and a built frontend (`npm run build` in
frontend/). Skipped otherwise.
"""

from __future__ import annotations

import socket
import os
import shutil
import threading
import time
from pathlib import Path

import pytest

playwright = pytest.importorskip('playwright.sync_api')
OFFLINE = os.environ.get('NOESIS_OFFLINE_BROWSER') == '1'
DIST = Path(__file__).resolve().parents[3] / 'frontend' / 'dist'
if not (DIST / 'index.html').exists():
    pytest.skip('frontend/dist is not built', allow_module_level=True)

import uvicorn  # noqa: E402

from backend.api.app import create_app  # noqa: E402
from backend.config import load_settings  # noqa: E402
from backend.persistence.store import Store  # noqa: E402


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]


@pytest.fixture(scope='module')
def server(tmp_path_factory):
    settings = load_settings({'NOESIS_DEMO_MODE': 'true', 'NOESIS_DATA_DIR': str(tmp_path_factory.mktemp('data'))})
    app = create_app(settings, store=Store(':memory:'), static_dir=DIST)
    if OFFLINE:
        from starlette.testclient import TestClient
        from .offline import bundle_for_browser
        with TestClient(app) as client:
            yield (client, bundle_for_browser())
        return
    port = _free_port()
    config = uvicorn.Config(app, host='127.0.0.1', port=port, log_level='warning')
    instance = uvicorn.Server(config)
    thread = threading.Thread(target=instance.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not instance.started and time.time() < deadline:
        time.sleep(0.05)
    yield f'http://127.0.0.1:{port}'
    instance.should_exit = True
    thread.join(timeout=5)


@pytest.fixture(scope='module')
def browser():
    with playwright.sync_playwright() as p:
        instance = p.chromium.launch(executable_path=os.environ.get('NOESIS_CHROMIUM') or shutil.which('chromium') or None)
        yield instance
        instance.close()


@pytest.fixture
def page(browser, server):
    context = browser.new_context(viewport={'width': 1400, 'height': 860})
    page = context.new_page()
    errors: list[str] = []
    page.on('pageerror', lambda error: errors.append(str(error)))
    if OFFLINE:
        from .offline import mount
        mount(page, *server)
    else:
        page.goto(server)
    page.wait_for_selector('.demo-flag:visible')
    yield page
    assert errors == [], errors
    context.close()


def scan_demo(page, ref: str | None = None):
    if ref:
        page.fill('input[aria-label^="Branch"]', ref)
    page.click('button[type=submit]')
    page.wait_for_selector('.tabs-center .tab.is-active:not([disabled])', timeout=15_000)


def test_scan_and_navigate_views(page):
    assert page.locator('.demo-flag').is_visible()
    scan_demo(page)
    assert page.locator('#app [id]').evaluate_all('els => els.length === new Set(els.map(e => e.id)).size')
    for key, label in [('2', 'Treemap'), ('3', 'Evidence'), ('4', 'Review paths'), ('1', 'Dependency graph')]:
        page.locator('body').press(key)
        assert page.locator('.tabs-center .tab.is-active').inner_text() == label
    assert float(page.locator('.graph-canvas').get_attribute('data-draw-ms')) >= 0
    assert page.locator('.statusbar').inner_text().count('22/22 inspected') == 1


def test_tree_selection_drives_inspector_impact_and_outline(page):
    scan_demo(page)
    page.click('.tree-row:has-text("config.py") >> nth=0')
    assert page.locator('.file-title').inner_text() == 'core/config.py'
    page.click('button:has-text("Dependency impact")')
    page.wait_for_selector('.figures')
    assert page.locator('.figures dd').first.inner_text() == '4'
    page.locator('body').press('6')
    assert 'FALLBACK_SIGNING_KEY' in page.locator('.outline').inner_text()
    assert 'dev-only-3f9a1c7e2b' not in page.content()


def test_keyboard_tree_navigation(page):
    scan_demo(page)
    tree = page.locator('[role=tree]')
    tree.focus()
    tree.press('End')
    tree.press('Enter')
    assert page.locator('.file-title').inner_text() == 'pyproject.toml'
    tree.press('Home')
    assert page.locator('.tree-row').first.get_attribute('aria-expanded') == 'true'
    tree.press('ArrowLeft')
    assert page.locator('.tree-row').first.get_attribute('aria-expanded') == 'false'
    tree.press('ArrowRight')
    assert page.locator('.tree-row').first.get_attribute('aria-expanded') == 'true'


def test_search_and_filters(page):
    scan_demo(page)
    page.locator('body').press('/')
    page.keyboard.type('get_current')
    page.wait_for_selector('.search-hit')
    assert 'get_current_user' in page.locator('.search-hit').first.inner_text()
    page.fill('.left-search input', 'cat:secret')
    # The page CSP forbids eval, so waits use locators rather than wait_for_function.
    playwright.expect(page.locator('.search-hit .search-loc').first).to_contain_text('core/config.py')
    page.locator('.search-hit').first.click()
    assert page.locator('.tabs-center .tab.is-active').inner_text() == 'Outline'


def test_evidence_filter_and_command_palette(page):
    scan_demo(page)
    page.locator('body').press('3')
    page.click('.chip:has-text("secret")')
    assert page.locator('.etable-row:not(.etable-head)').count() == 1
    page.keyboard.press('Control+k')
    page.keyboard.type('42')
    page.keyboard.press('Enter')
    assert page.locator('.dialog h2').inner_text() == '42'
    page.keyboard.press('Escape')
    assert page.locator('.dialog').count() == 0


def test_compare_two_refs(page):
    scan_demo(page, ref='v1')
    page.fill('input[aria-label^="Branch"]', '')
    scan_demo(page)
    page.locator('body').press('7')
    option = page.locator('.compare select option:has-text(" v1 ")')
    playwright.expect(option).to_have_count(1)
    page.select_option('.compare select', value=option.get_attribute('value'))
    page.wait_for_selector('.compare-head')
    text = page.locator('.compare').inner_text()
    assert 'api/routes/reports.py' in text and 'services/billing.py, services/notify.py' in text


def test_error_states(page, server):
    page.fill('#repo-url', 'https://gitlab.com/a/b')
    page.click('button[type=submit]')
    assert 'repository root' in page.locator('.scan-error').inner_text()
    page.fill('#repo-url', 'https://github.com/noesis-demo/inventory-service')
    page.fill('input[aria-label^="Branch"]', 'no-such-branch')
    page.click('button[type=submit]')
    page.wait_for_selector('.error-text', timeout=10_000)
    assert 'not found' in page.locator('.error-text').inner_text().lower()
    if OFFLINE:
        page.evaluate("location.hash = '#/scan/00000000-0000-0000-0000-000000000000'")
    else:
        page.goto(f'{server}/#/scan/00000000-0000-0000-0000-000000000000')
    page.wait_for_selector('.scan-error:not(:empty)', timeout=10_000)
    assert 'Session not found' in page.locator('.scan-error').inner_text()


def test_sample_source_view_redaction(page):
    page.click('button:has-text("Open sample workspace")')
    page.wait_for_selector('.tabs-center .tab.is-active:not([disabled])')
    page.click('.tree-row:has-text("config.py") >> nth=0')
    assert page.locator('.source-line').count() == 0
    page.click('button:has-text("Inspect source")')
    page.wait_for_selector('.source-line')
    assert page.locator('.source-line.has-evidence').count() > 0
    assert 'FALLBACK_SIGNING_KEY' in page.locator('.source-scroll').inner_text()
    assert 'dev-only-3f9a1c7e2b' not in page.content()
    assert page.locator('.source-number').first.inner_text() == '1'
