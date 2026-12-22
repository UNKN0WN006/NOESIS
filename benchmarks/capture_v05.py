"""Capture the actual v0.5 workbench in the network-free browser harness."""
from pathlib import Path
import os
import shutil
from playwright.sync_api import sync_playwright
from starlette.testclient import TestClient
from backend.config import load_settings
from backend.api.app import create_app
from backend.tests.e2e.offline import bundle_for_browser, mount

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/screenshots'

def main():
    OUT.mkdir(parents=True, exist_ok=True)
    bundle = bundle_for_browser()
    with TestClient(create_app(load_settings({'NOESIS_DEMO_MODE':'true'}))) as client, sync_playwright() as p:
        browser = p.chromium.launch(executable_path=os.environ.get('NOESIS_CHROMIUM') or shutil.which('chromium') or None)
        page = browser.new_page(viewport={'width':1440,'height':920},device_scale_factor=1)
        mount(page, client, bundle)
        page.wait_for_selector('.sample-launch')
        page.evaluate('document.fonts.ready')
        page.screenshot(path=OUT/'start.png')
        page.click('.sample-launch')
        page.wait_for_selector('.tabs-center .tab.is-active:not([disabled])')
        page.click('.tree-row:has-text("db.py") >> nth=0')
        page.wait_for_timeout(300)
        page.screenshot(path=OUT/'graph.png')
        page.locator('body').press('2'); page.wait_for_timeout(200); page.screenshot(path=OUT/'treemap.png')
        page.locator('body').press('3'); page.wait_for_timeout(200); page.screenshot(path=OUT/'evidence.png')
        page.click('button:has-text("Dependency impact")'); page.wait_for_selector('.figures'); page.screenshot(path=OUT/'impact.png')
        page.click('.tree-row:has-text("config.py") >> nth=0')
        page.click('button:has-text("Inspect source")'); page.wait_for_selector('.source-line'); page.locator('.source-scroll').scroll_into_view_if_needed(); page.screenshot(path=OUT/'source.png')
        # Scan another ref and compare it against the first.
        page.fill('input[aria-label^="Branch"]','v1'); page.click('button[type=submit]')
        page.wait_for_function("document.querySelector('.statusbar').innerText.includes('completed')")
        page.wait_for_timeout(900); page.locator('body').press('7'); page.wait_for_selector('.compare select option:nth-child(2)',state='attached')
        opts=page.locator('.compare select option').all(); page.select_option('.compare select',value=opts[1].get_attribute('value')); page.wait_for_selector('.compare-head'); page.screenshot(path=OUT/'compare.png')
        browser.close()

if __name__=='__main__': main()
