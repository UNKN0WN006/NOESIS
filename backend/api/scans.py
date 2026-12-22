"""Scan lifecycle: queueing, cancellation, recovery and expiry."""

from __future__ import annotations

import logging
import threading
import time
import uuid
from collections import OrderedDict
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable

from ..analysis.evidence.redact import sanitize_message
from ..analysis.graph.impact import ImpactAnalyzer
from ..analysis.indexing.search import SearchIndex
from ..config import Settings
from ..ingestion.github import Cancelled, GitHubError
from ..ingestion.transport import Transport
from ..models import AnalyzeRequest, parse_github_url
from ..persistence.store import Store
from ..pipeline import ScanContext, run_scan

logger = logging.getLogger('noesis.scans')
MAX_PENDING_SCANS = 16
SWEEP_INTERVAL_S = 600


class QueueFull(Exception):
    pass


class ScanManager:
    def __init__(self, settings: Settings, store: Store, transport_factory: Callable[[], Transport],
                 sleep: Callable[[float], None] | None = None):
        self.settings = settings
        self.store = store
        self._transport_factory = transport_factory
        self._sleep = sleep
        self._executor = ThreadPoolExecutor(max_workers=settings.max_concurrent_scans, thread_name_prefix='scan')
        self._cancels: dict[str, threading.Event] = {}
        self._lock = threading.Lock()
        self._analyzers: OrderedDict[str, tuple[ImpactAnalyzer, SearchIndex]] = OrderedDict()
        self._stop = threading.Event()
        recovered = store.recover_interrupted()
        if recovered:
            logger.warning('Marked %d interrupted scans as failed', recovered)
        self.sweep()
        self._sweeper = threading.Thread(target=self._sweep_loop, name='scan-sweeper', daemon=True)
        self._sweeper.start()

    # Lifecycle ------------------------------------------------------------------

    def start(self, request: AnalyzeRequest) -> dict[str, Any]:
        owner, repo = parse_github_url(request.repo_url)
        with self._lock:
            active = sum(1 for event in self._cancels.values() if not event.is_set())
            if active >= MAX_PENDING_SCANS:
                raise QueueFull(f'{active} scans are already queued or running')
            scan_id = str(uuid.uuid4())
            cancel = threading.Event()
            self._cancels[scan_id] = cancel
        self.store.create_scan(scan_id, request.repo_url, request.ref, self.settings.demo_mode)
        context = ScanContext(
            scan_id=scan_id, owner=owner, repo=repo, repo_url=request.repo_url, ref=request.ref,
            settings=self.settings, store=self.store, transport=self._transport_factory(), cancel=cancel,
            demo=self.settings.demo_mode, sleep=self._sleep,
        )
        self._executor.submit(self._run, context)
        scan = self.store.get_scan(scan_id)
        return {
            'session_id': scan_id, 'repo_url': request.repo_url, 'ref': request.ref, 'status': 'queued',
            'demo': self.settings.demo_mode, 'created_at': scan['created_at'] if scan else time.time(),
        }

    def _run(self, ctx: ScanContext) -> None:
        try:
            if ctx.cancel.is_set():
                raise Cancelled()
            self.store.update_scan(ctx.scan_id, status='running', stage='Starting')
            result = run_scan(ctx)
            ctx.check_cancel()
            ctx.log('info', f'Scan complete in {ctx.stats.elapsed_ms} ms')
            self.store.finish_scan(ctx.scan_id, 'completed', result=result.to_wire(), stats=ctx.stats.model_dump())
        except Cancelled:
            ctx.log('warn', 'Scan cancelled')
            self.store.finish_scan(ctx.scan_id, 'cancelled', error='Cancelled by request', stats=ctx.stats.model_dump())
        except GitHubError as exc:
            ctx.log('error', str(exc))
            self.store.finish_scan(ctx.scan_id, 'failed', error=str(exc), stats=ctx.stats.model_dump())
        except Exception as exc:  # noqa: BLE001 - the worker must record every failure
            logger.exception('Scan %s failed', ctx.scan_id)
            message = sanitize_message(f'Internal error: {type(exc).__name__}: {exc}', 500)
            ctx.log('error', message)
            self.store.finish_scan(ctx.scan_id, 'failed', error=message, stats=ctx.stats.model_dump())
        finally:
            with self._lock:
                self._cancels.pop(ctx.scan_id, None)

    def cancel(self, scan_id: str) -> bool:
        with self._lock:
            event = self._cancels.get(scan_id)
        if event is None:
            return False
        event.set()
        return True

    def shutdown(self) -> None:
        self._stop.set()
        with self._lock:
            for event in self._cancels.values():
                event.set()
        self._executor.shutdown(wait=True, cancel_futures=False)

    def sweep(self) -> dict[str, int]:
        return self.store.purge(self.settings.scan_ttl_hours * 3600, self.settings.max_stored_scans, self.settings.parse_cache_max_rows)

    def _sweep_loop(self) -> None:
        while not self._stop.wait(SWEEP_INTERVAL_S):
            try:
                removed = self.sweep()
                if any(removed.values()):
                    logger.info('Sweep removed %s', removed)
            except Exception:  # noqa: BLE001
                logger.exception('Sweep failed')

    # Per-scan indexes -------------------------------------------------------------

    def analyzers(self, scan_id: str) -> tuple[ImpactAnalyzer, SearchIndex] | None:
        with self._lock:
            cached = self._analyzers.get(scan_id)
            if cached:
                self._analyzers.move_to_end(scan_id)
                return cached
        result = self.store.get_result(scan_id)
        if result is None:
            return None
        built = (ImpactAnalyzer(result.get('graph', {}), result.get('files', []), result.get('coverage', {})), SearchIndex.from_result(result))
        with self._lock:
            self._analyzers[scan_id] = built
            while len(self._analyzers) > 8:
                self._analyzers.popitem(last=False)
        return built
