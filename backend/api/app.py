"""HTTP API (Starlette) and static hosting for the workbench.

v0.3 endpoints keep their paths and response shapes:
  POST /api/analyze
  GET  /api/analyze/{id}/progress
  GET  /api/analyze/{id}/result
  GET  /api/health
"""

from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable

from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.concurrency import run_in_threadpool
from starlette.middleware import Middleware
from starlette.middleware.cors import CORSMiddleware
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .. import __version__
from ..analysis.compare import compare_results
from ..config import Settings
from ..ingestion.fixture import FixtureTransport
from ..ingestion.transport import RequestsTransport, Transport
from ..analysis.evidence.redact import redact
from ..ingestion.github import GitHubClient, GitHubError
from ..models import parse_github_url, TERMINAL_STATUSES, AnalysisProgress, AnalysisStatus, AnalyzeRequest, LogEntry, ScanStats
from ..persistence.store import Store
from .scans import QueueFull, ScanManager

logger = logging.getLogger('noesis.api')
MAX_BODY_BYTES = 4_096
DEMO_ROOT = Path(__file__).resolve().parent.parent / 'demo' / 'repos'
FRONTEND_DIST = Path(__file__).resolve().parents[2] / 'frontend' / 'dist'

SECURITY_HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'Referrer-Policy': 'no-referrer',
    'X-Frame-Options': 'DENY',
    'Content-Security-Policy': (
        "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"
    ),
}


class SecurityHeaders:
    """Pure ASGI middleware; adds headers without buffering the body."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        is_api = scope['path'].startswith('/api/')

        async def send_with_headers(message):
            if message['type'] == 'http.response.start':
                headers = list(message.get('headers', []))
                present = {name.lower() for name, _ in headers}
                for key, value in SECURITY_HEADERS.items():
                    if key.lower().encode() not in present:
                        headers.append((key.lower().encode(), value.encode()))
                if is_api and b'cache-control' not in present:
                    headers.append((b'cache-control', b'no-store'))
                message = {**message, 'headers': headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)


class LocalOnly:
    """Reject remote peers, DNS rebinding and cross-origin browser requests."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] == 'http':
            from urllib.parse import urlsplit
            headers = dict(scope.get('headers', []))
            host = headers.get(b'host', b'').decode('latin1')
            origin = headers.get(b'origin', b'').decode('latin1')
            peer = (scope.get('client') or ('', 0))[0]
            try:
                hostname = urlsplit('http://' + host).hostname
            except ValueError:
                hostname = None
            if (peer not in ('127.0.0.1', '::1') or hostname not in ('localhost', '127.0.0.1', '::1')
                    or (origin and origin not in ('http://' + host, 'https://' + host))):
                await _error(403, 'Live workbench is local-only')(scope, receive, send)
                return
        await self.app(scope, receive, send)


def _iso(epoch: float | None) -> str | None:
    if epoch is None:
        return None
    return datetime.fromtimestamp(epoch, UTC).isoformat().replace('+00:00', 'Z')


def _error(status: int, detail: Any) -> JSONResponse:
    return JSONResponse({'detail': detail}, status_code=status)


def default_transport_factory(settings: Settings) -> Callable[[], Transport]:
    if settings.demo_mode:
        fixture = FixtureTransport.from_directory(settings.github_api, DEMO_ROOT)
        fixture.record_requests = False
        return lambda: fixture
    shared = RequestsTransport()
    return lambda: shared


def create_app(settings: Settings, transport_factory: Callable[[], Transport] | None = None,
               store: Store | None = None, sleep: Callable[[float], None] | None = None,
               static_dir: Path | None = FRONTEND_DIST) -> Starlette:
    if not settings.demo_mode and settings.host not in ('127.0.0.1', '::1', 'localhost'):
        raise ValueError('Live analysis must bind to loopback')
    # A public fixture instance never opens a live workspace database.
    if settings.demo_mode and transport_factory is None:
        store = None
    owns_store = store is None
    store = store or Store(':memory:' if settings.demo_mode else settings.database_path)
    factory = transport_factory or default_transport_factory(settings)
    manager = ScanManager(settings, store, factory, sleep=sleep)

    async def read_json(request: Request) -> Any:
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_BODY_BYTES:
                raise ValueError('Request body too large')
        try:
            return json.loads(body or b'{}')
        except ValueError as exc:
            raise ValueError('Request body is not valid JSON') from exc

    async def analyze(request: Request) -> Response:
        try:
            payload = await read_json(request)
            analyze_request = AnalyzeRequest.model_validate(payload)
        except ValidationError as exc:
            return _error(422, [{'loc': list(e['loc']), 'msg': e['msg']} for e in exc.errors(include_url=False, include_context=False)])
        except ValueError as exc:
            return _error(400, str(exc))
        if settings.demo_mode and transport_factory is None:
            if parse_github_url(analyze_request.repo_url) != ('noesis-demo', 'inventory-service'):
                return _error(403, 'Public demo accepts only the bundled sample repository')
        try:
            created = await run_in_threadpool(manager.start, analyze_request)
        except QueueFull as exc:
            return _error(429, str(exc))
        created['created_at'] = _iso(created['created_at'])
        return JSONResponse(created)

    def _scan_or_404(scan_id: str) -> dict | None:
        return store.get_scan(scan_id) if len(scan_id) <= 64 else None

    async def progress(request: Request) -> Response:
        scan_id = request.path_params['scan_id']
        scan = await run_in_threadpool(_scan_or_404, scan_id)
        if scan is None:
            return _error(404, 'Session not found')
        logs = await run_in_threadpool(store.logs, scan_id)
        body = AnalysisProgress(
            session_id=scan_id, repo_url=scan['repo_url'], status=scan['status'], progress=scan['progress'],
            stage=scan['stage'], error=scan['error'], demo=scan['demo'],
            stats=ScanStats.model_validate(scan['stats'] or {}),
            log_lines=[LogEntry(timestamp=datetime.fromtimestamp(row['ts'], UTC), level=row['level'], message=row['message']) for row in logs],
        )
        return JSONResponse(body.model_dump(mode='json'))

    async def result(request: Request) -> Response:
        scan_id = request.path_params['scan_id']
        scan = await run_in_threadpool(_scan_or_404, scan_id)
        if scan is None:
            return _error(404, 'Session not found')
        status = scan['status']
        if status in ('queued', 'running'):
            return _error(202, f'Analysis {status}. Poll /progress.')
        if status != 'completed':
            return _error(409, scan['error'] or f'Analysis {status}')
        data = await run_in_threadpool(store.get_result, scan_id)
        if data is None:
            return _error(500, 'Result not available')
        return JSONResponse(data)

    async def cancel(request: Request) -> Response:
        scan_id = request.path_params['scan_id']
        scan = await run_in_threadpool(_scan_or_404, scan_id)
        if scan is None:
            return _error(404, 'Session not found')
        if AnalysisStatus(scan['status']) in TERMINAL_STATUSES:
            return JSONResponse({'session_id': scan_id, 'status': scan['status'], 'cancelled': False})
        manager.cancel(scan_id)
        return JSONResponse({'session_id': scan_id, 'status': 'cancelling', 'cancelled': True})

    async def scans(request: Request) -> Response:
        repo_url = request.query_params.get('repo_url') or None
        try:
            limit = min(200, max(1, int(request.query_params.get('limit', '50'))))
        except ValueError:
            return _error(400, 'limit must be an integer')
        rows = await run_in_threadpool(store.list_scans, repo_url, limit)
        for row in rows:
            row['created_at'] = _iso(row['created_at'])
            row['finished_at'] = _iso(row['finished_at'])
        return JSONResponse({'items': rows})

    async def with_analyzers(request: Request):
        scan_id = request.path_params['scan_id']
        scan = await run_in_threadpool(_scan_or_404, scan_id)
        if scan is None:
            return None, _error(404, 'Session not found')
        if scan['status'] != 'completed':
            return None, _error(409, 'Scan is not complete')
        return await run_in_threadpool(manager.analyzers, scan_id), None

    async def impact(request: Request) -> Response:
        path = request.query_params.get('path', '')
        if not path or len(path) > 1_000:
            return _error(400, 'path is required')
        analyzers, error = await with_analyzers(request)
        if error:
            return error
        try:
            limit = min(5_000, max(1, int(request.query_params.get('limit', '500'))))
        except ValueError:
            return _error(400, 'limit must be an integer')
        return JSONResponse(await run_in_threadpool(analyzers[0].query, path, limit))

    async def search(request: Request) -> Response:
        query = request.query_params.get('q', '').strip()
        if len(query) > 200:
            return _error(400, 'Query too long')
        analyzers, error = await with_analyzers(request)
        if error:
            return error
        try:
            limit = min(500, max(1, int(request.query_params.get('limit', '100'))))
        except ValueError:
            return _error(400, 'limit must be an integer')
        return JSONResponse(await run_in_threadpool(analyzers[1].search, query, limit))

    async def compare(request: Request) -> Response:
        base_id = request.query_params.get('base', '')
        head_id = request.query_params.get('head', '')
        base = await run_in_threadpool(store.get_result, base_id) if base_id else None
        head = await run_in_threadpool(store.get_result, head_id) if head_id else None
        if base is None or head is None:
            return _error(404, 'Both scans must exist and be complete')
        try:
            return JSONResponse(compare_results(base, head))
        except ValueError as exc:
            return _error(400, str(exc))

    async def source(request: Request) -> Response:
        scan_id = request.path_params['scan_id']
        path = request.query_params.get('path', '')
        try:
            line = min(1_000_000, max(1, int(request.query_params.get('line', '1'))))
        except ValueError:
            return _error(400, 'Invalid line number')
        data = await run_in_threadpool(store.get_result, scan_id)
        if data is None or bool(data.get('demo')) != settings.demo_mode:
            return _error(404, 'Scan not available')
        file = next((f for f in data.get('files', []) if f['path'] == path and f.get('inspected')), None)
        if not file or not file.get('sha') or file.get('size', 0) > min(settings.source_budget.max_file_bytes, 200_000):
            return _error(404, 'Source unavailable or outside preview budget')
        owner, repo = parse_github_url(data['repo_url'])
        client = GitHubClient(factory(), settings.github_api, None if settings.demo_mode else settings.github_token,
                              timeout_s=settings.request_timeout_s, max_retries=0, max_rate_limit_wait_s=0)
        try:
            raw = await run_in_threadpool(client.blob, owner, repo, file['sha'], file['size'])
        except GitHubError:
            return _error(502, 'Source could not be retrieved')
        if b'\x00' in raw:
            return _error(415, 'Binary source')
        original = raw.decode('utf-8', errors='replace')
        safe = redact(original)
        # Multiline private-key masking may collapse lines. Fail closed instead
        # of displaying incorrectly numbered or partially masked source.
        lines = safe.splitlines()
        if len(lines) != len(original.splitlines()):
            lines = ['[withheld: multiline redaction]'] * len(original.splitlines())
        start = max(0, min(line - 1, max(0, len(lines) - 1)) - 30)
        end = min(len(lines), start + 120)
        return JSONResponse({'path': path, 'sha': file['sha'], 'start': start + 1, 'total_lines': len(lines),
                             'lines': lines[start:end], 'redaction': 'best effort; inspect only authorised source'})

    async def health(request: Request) -> Response:
        return JSONResponse({
            'status': 'healthy', 'version': __version__,
            'timestamp': datetime.now(UTC).isoformat().replace('+00:00', 'Z'),
            'active_sessions': len(manager._cancels),
            'demo_mode': settings.demo_mode,
        })

    async def config_view(request: Request) -> Response:
        cache = await run_in_threadpool(store.cache_stats)
        return JSONResponse({**settings.public_view(), 'version': __version__, 'parse_cache': cache})

    routes = [
        Route('/api/analyze', analyze, methods=['POST']),
        Route('/api/analyze/{scan_id}/progress', progress, methods=['GET']),
        Route('/api/analyze/{scan_id}/result', result, methods=['GET']),
        Route('/api/analyze/{scan_id}/cancel', cancel, methods=['POST']),
        Route('/api/scans', scans, methods=['GET']),
        Route('/api/scans/compare', compare, methods=['GET']),
        Route('/api/scans/{scan_id}/impact', impact, methods=['GET']),
        Route('/api/scans/{scan_id}/search', search, methods=['GET']),
        Route('/api/scans/{scan_id}/source', source, methods=['GET']),
        Route('/api/health', health, methods=['GET']),
        Route('/api/config', config_view, methods=['GET']),
    ]
    if static_dir is not None and (static_dir / 'index.html').exists():
        index = static_dir / 'index.html'

        async def spa(request: Request) -> Response:
            return FileResponse(index)

        routes.append(Mount('/assets', app=StaticFiles(directory=static_dir / 'assets'), name='assets'))
        routes.append(Route('/', spa, methods=['GET']))

    middleware = [Middleware(SecurityHeaders)]
    if not settings.demo_mode:
        middleware.append(Middleware(LocalOnly))
    if settings.frontend_origins:
        middleware.append(Middleware(CORSMiddleware, allow_origins=list(settings.frontend_origins),
                                     allow_methods=['GET', 'POST'], allow_headers=['Content-Type']))

    @asynccontextmanager
    async def lifespan(app: Starlette):
        yield
        await run_in_threadpool(manager.shutdown)
        if owns_store:
            store.close()

    app = Starlette(routes=routes, middleware=middleware, lifespan=lifespan)
    app.state.manager = manager
    app.state.store = store
    return app
