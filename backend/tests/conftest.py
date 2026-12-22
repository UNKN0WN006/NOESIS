from __future__ import annotations

import threading
from pathlib import Path

import pytest

from backend.config import AUTHENTICATED_BUDGET, Settings
from backend.ingestion.fixture import FixtureRepo, FixtureTransport
from backend.persistence.store import Store
from backend.pipeline import ScanContext, run_scan

API = 'https://api.github.test'
REPO_URL = 'https://github.com/acme/widget'
DEMO_ROOT = Path(__file__).resolve().parents[1] / 'demo' / 'repos'


def make_transport(refs: dict[str, dict[str, str | bytes]] | None = None, files: dict[str, str | bytes] | None = None, **kwargs) -> FixtureTransport:
    if refs is None:
        refs = {'main': files or {}}
    encoded = {ref: {path: content.encode() if isinstance(content, str) else content for path, content in tree.items()} for ref, tree in refs.items()}
    return FixtureTransport(api_base=API, repos={('acme', 'widget'): FixtureRepo(refs=encoded)}, **kwargs)


def make_settings(tmp_path: Path | None = None, **overrides) -> Settings:
    base = dict(github_api=API, data_dir=tmp_path or Path('/tmp/noesis-tests'), source_budget=AUTHENTICATED_BUDGET, max_retries=2)
    base.update(overrides)
    return Settings(**base)


_counter = iter(range(1, 10_000_000))


def scan(transport: FixtureTransport, settings: Settings | None = None, store: Store | None = None, ref: str | None = None,
         cancel: threading.Event | None = None, scan_id: str | None = None):
    settings = settings or make_settings()
    store = store or Store(':memory:')
    scan_id = scan_id or f'scan-{next(_counter)}'
    store.create_scan(scan_id, REPO_URL, ref, False)
    context = ScanContext(
        scan_id=scan_id, owner='acme', repo='widget', repo_url=REPO_URL, ref=ref, settings=settings, store=store,
        transport=transport, cancel=cancel or threading.Event(), sleep=lambda seconds: None,
    )
    return run_scan(context), store, context


@pytest.fixture
def store():
    instance = Store(':memory:')
    yield instance
    instance.close()


def volatile_free(wire: dict) -> dict:
    """Drop fields that legitimately differ between two scans of one commit."""
    data = dict(wire)
    for key in ('session_id', 'created_at', 'diagnostics'):
        data.pop(key, None)
    data['coverage'] = {k: v for k, v in data['coverage'].items() if k != 'cache_hits'}
    data['modules'] = [{k: v for k, v in m.items() if k != 'cached'} for m in data['modules']]
    return data
