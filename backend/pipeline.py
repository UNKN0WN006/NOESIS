"""One scan, end to end: GitHub -> selection -> cache/fetch -> parse -> report.

Runs on a worker thread. Network requests dominate, so blob downloads use a
bounded thread pool; parsing stays on the scan thread because it is CPU-bound
and the GIL would serialise it anyway.
"""

from __future__ import annotations

import logging
import threading
import time
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import dataclass, field
from typing import Callable

from .analysis.engine import InspectedFile, ScanSnapshot, build_report
from .analysis.evidence.redact import sanitize_message
from .analysis.parsers import PARSER_VERSION, ParseResult, parse_source
from .config import Settings
from .ingestion.classify import is_ignored
from .ingestion.github import Cancelled, EmptyRepository, GitHubClient, GitHubError, RateLimited
from .ingestion.selection import Candidate, select_sources
from .ingestion.transport import Transport
from .integrations import bob
from .models import AnalysisResult, ScanStats
from .persistence.store import Store

logger = logging.getLogger('noesis.pipeline')


@dataclass
class ScanContext:
    scan_id: str
    owner: str
    repo: str
    repo_url: str
    ref: str | None
    settings: Settings
    store: Store
    transport: Transport
    cancel: threading.Event = field(default_factory=threading.Event)
    demo: bool = False
    sleep: Callable[[float], None] | None = None
    stats: ScanStats = field(default_factory=ScanStats)
    started: float = field(default_factory=time.perf_counter)

    def log(self, level: str, message: str) -> None:
        message = sanitize_message(message)
        self.store.append_log(self.scan_id, level, message)
        logger.log(getattr(logging, {'warn': 'WARNING'}.get(level, level.upper())), '[%s] %s', self.scan_id[:8], message)

    def progress(self, stage: str, percent: int) -> None:
        self.stats.elapsed_ms = int((time.perf_counter() - self.started) * 1000)
        self.store.update_scan(self.scan_id, stage=stage, progress=max(0, min(99, percent)), stats=self.stats.model_dump())

    def check_cancel(self) -> None:
        if self.cancel.is_set():
            raise Cancelled()


def _decode(content: bytes) -> str | None:
    if b'\x00' in content[:8192]:
        return None
    return content.decode('utf-8', errors='replace')


def run_scan(ctx: ScanContext) -> AnalysisResult:
    settings = ctx.settings
    timings: dict[str, float] = {}
    mark = time.perf_counter()

    def lap(name: str) -> None:
        nonlocal mark
        now = time.perf_counter()
        timings[name] = round((now - mark) * 1000, 1)
        mark = now

    client = GitHubClient(
        ctx.transport, settings.github_api, None if ctx.demo else settings.github_token,
        timeout_s=settings.request_timeout_s, max_retries=settings.max_retries,
        max_rate_limit_wait_s=settings.max_rate_limit_wait_s, cancel=ctx.cancel, sleep=ctx.sleep,
    )

    def sync_request_stats() -> None:
        ctx.stats.requests = client.stats.requests
        ctx.stats.retries = client.stats.retries
        ctx.stats.rate_limit_remaining = client.stats.rate_limit_remaining

    ctx.progress('Resolving repository', 3)
    ctx.log('info', f'Resolving {ctx.owner}/{ctx.repo}' + (f' at {ctx.ref}' if ctx.ref else ''))
    meta = client.repository(ctx.owner, ctx.repo)
    default_branch = meta.get('default_branch') or 'main'
    ref = ctx.ref or default_branch
    snapshot = ScanSnapshot(owner=ctx.owner, repo=ctx.repo, repo_url=ctx.repo_url, tree=[], inspected=[],
                            ref=ref, default_branch=default_branch)
    try:
        commit_sha, tree_sha = client.resolve_commit(ctx.owner, ctx.repo, ref)
    except EmptyRepository:
        ctx.log('warn', 'Repository has no commits')
        snapshot.empty_repository = True
        sync_request_stats()
        lap('resolve')
        return build_report(snapshot, ctx.scan_id, ctx.demo, {'stages_ms': timings})
    snapshot.commit_sha = commit_sha
    ctx.store.update_scan(ctx.scan_id, commit_sha=commit_sha)
    ctx.log('info', f'{ref} -> commit {commit_sha[:12]}')
    lap('resolve')
    ctx.check_cancel()

    ctx.progress('Reading tree', 8)
    entries, truncated = client.tree(ctx.owner, ctx.repo, tree_sha)
    blobs = sorted((e for e in entries if e.get('type') == 'blob' and isinstance(e.get('path'), str)), key=lambda e: e['path'])
    if len(blobs) > settings.max_tree_entries:
        snapshot.tree_capped = len(blobs) - settings.max_tree_entries
        blobs = blobs[:settings.max_tree_entries]
        ctx.log('warn', f'Tree capped at {settings.max_tree_entries} entries; {snapshot.tree_capped} dropped')
    snapshot.tree = blobs
    snapshot.tree_truncated = truncated
    if truncated:
        ctx.log('warn', 'GitHub returned a truncated tree; coverage is partial')
    visible = [e for e in blobs if not is_ignored(e['path'])]
    ctx.stats.files_total = len(visible)
    ctx.log('info', f'Tree: {len(blobs)} blobs, {len(visible)} after excluding vendored and binary paths')
    lap('tree')
    ctx.check_cancel()

    ctx.progress('Selecting files', 12)
    cached_keys = ctx.store.cached_keys((e['sha'] for e in visible if e.get('sha')), PARSER_VERSION)
    selection = select_sources(visible, settings.source_budget, cached_keys)
    ctx.stats.files_selected = len(selection.fetch) + len(selection.cached)
    ctx.log('info', (
        f'Selected {len(selection.fetch) + len(selection.cached)} files ({selection.inspected_bytes} bytes): '
        f'{len({(c.sha, c.language) for c in selection.fetch})} unique parse jobs, {len(selection.cached)} cached paths; {selection.skipped_budget} over budget, '
        f'{selection.skipped_oversize} over the per-file limit, {selection.duplicates} shared blob paths'
    ))
    lap('select')

    inspected: list[InspectedFile] = []
    to_fetch: list[Candidate] = list(selection.fetch)
    for candidate in selection.cached:
        data = ctx.store.get_parse(candidate.sha, candidate.language or '', PARSER_VERSION)
        if data is None:
            to_fetch.append(candidate)  # evicted between lookup and use
            continue
        parsed = ParseResult.from_dict(data)
        inspected.append(InspectedFile(candidate.path, candidate.sha, candidate.size, candidate.language or '', parsed, cached=True))
        ctx.stats.cache_hits += 1
        if not parsed.ok:
            ctx.stats.parse_failures += 1
    ctx.stats.files_inspected = len(inspected)
    if selection.cached:
        ctx.log('info', f'Reused {ctx.stats.cache_hits} parse results by blob SHA')
    lap('cache')

    configs = {c.path: c for c in selection.resolution_configs}
    # A parse is content-addressed; an import is path-addressed.
    groups: dict[tuple[str, str | None], list[Candidate]] = {}
    for candidate in to_fetch:
        groups.setdefault((candidate.sha, candidate.language), []).append(candidate)
    work: list[Candidate] = sorted([*configs.values(), *(group[0] for group in groups.values())], key=lambda c: c.path)

    def aliases(candidate):
        return groups.get((candidate.sha, candidate.language), [candidate])

    def failed(candidate, reason):
        snapshot.fetch_failures.extend((alias.path, reason) for alias in aliases(candidate))
    total = max(1, len(work))
    done = 0
    rate_limited = False
    parse_ms_total = 0.0
    # Keep the frontier bounded; network requests dominate this pass.
    with ThreadPoolExecutor(max_workers=settings.fetch_concurrency, thread_name_prefix='blob') as pool:
        pending: dict[Future, Candidate] = {}
        queue = list(reversed(work))
        while queue or pending:
            while queue and len(pending) < settings.fetch_concurrency * 2 and not rate_limited:
                candidate = queue.pop()
                pending[pool.submit(client.blob, ctx.owner, ctx.repo, candidate.sha, candidate.size)] = candidate
            if not pending:
                break
            finished, _ = wait(pending, timeout=0.5, return_when=FIRST_COMPLETED)
            if ctx.cancel.is_set():
                for future in pending:
                    future.cancel()
                raise Cancelled()
            for future in sorted(finished, key=lambda f: pending[f].path):
                candidate = pending.pop(future)
                done += 1
                try:
                    content = future.result()
                except Cancelled:
                    raise
                except RateLimited as exc:
                    rate_limited = True
                    failed(candidate, 'rate limited')
                    ctx.log('warn', f'{exc} Remaining files are skipped; the report is partial.')
                    continue
                except GitHubError as exc:
                    failed(candidate, str(exc))
                    ctx.log('warn', f'Could not fetch {candidate.path}: {exc}')
                    continue
                text = _decode(content)
                if candidate.path in configs:
                    if text is not None:
                        snapshot.resolution_configs[candidate.path] = text
                    continue
                if text is None:
                    failed(candidate, 'binary content')
                    continue
                parsed, parse_ms = parse_source(text, candidate.language or '')
                parse_ms_total += parse_ms
                # Failures are cached too: parsing is deterministic, so the
                # same blob fails the same way next time.
                ctx.store.put_parse(candidate.sha, candidate.language or '', PARSER_VERSION, parsed.to_dict())
                if not parsed.ok:
                    ctx.stats.parse_failures += 1
                    ctx.log('warn', f'Parser fallback for {candidate.path}: {parsed.error}')
                for alias in aliases(candidate):
                    inspected.append(InspectedFile(alias.path, alias.sha, alias.size, alias.language or '', parsed,
                                                   parse_ms=parse_ms if alias is candidate else 0.0))
                    if alias is not candidate and not parsed.ok:
                        ctx.stats.parse_failures += 1
                ctx.stats.files_inspected = len(inspected)
            sync_request_stats()
            ctx.stats.fetch_failures = len(snapshot.fetch_failures)
            ctx.progress('Fetching and parsing', 15 + int(65 * done / total))
        for candidate in reversed(queue):
            failed(candidate, 'skipped after rate limit')
    ctx.stats.fetch_failures = len(snapshot.fetch_failures)
    sync_request_stats()
    ctx.log('info', f'Inspected {len(inspected)} files ({ctx.stats.cache_hits} cached, {ctx.stats.parse_failures} parser fallbacks)')
    lap('fetch_parse')
    ctx.check_cancel()

    ctx.progress('Building graph and report', 85)
    snapshot.inspected = sorted(inspected, key=lambda item: item.path)
    diagnostics = {
        'stages_ms': timings,
        'parse_ms_uncached': round(parse_ms_total, 1),
        'requests': {'total': client.stats.requests, 'retries': client.stats.retries, 'rate_limit_remaining': client.stats.rate_limit_remaining},
        'selection': {
            'considered': selection.considered, 'download': len(selection.fetch), 'cached': len(selection.cached),
            'skipped_budget': selection.skipped_budget, 'skipped_oversize': selection.skipped_oversize,
            'duplicates': selection.duplicates, 'download_bytes': selection.fetch_bytes,
            'budget': settings.source_budget.__dict__,
        },
        'fetch_failures': [{'path': p, 'reason': r} for p, r in snapshot.fetch_failures[:100]],
    }
    result = build_report(snapshot, ctx.scan_id, ctx.demo, diagnostics)
    lap('report')
    ctx.log('info', f'Graph: {result.coverage.graph_nodes} modules, {result.coverage.graph_edges} import edges, {len(result.graph.cycles)} cycle groups')

    outcome: bob.BobOutcome | None = None
    if settings.bob_mode != 'local' and not ctx.demo:
        ctx.check_cancel()
        ctx.progress('External analyser', 92)
        outcome = _run_bob(ctx, result)
        lap('bob')
    result.diagnostics['stages_ms'] = timings
    if outcome:
        result.diagnostics['bob'] = outcome.__dict__
    export_dir = None if ctx.demo else (settings.export_dir or (settings.data_dir / 'exports' if settings.bob_mode != 'local' else None))
    if export_dir is not None:
        path = bob.write_export(export_dir, result, outcome)
        ctx.log('info', f'Export written to {path.name}')
    ctx.stats.elapsed_ms = int((time.perf_counter() - ctx.started) * 1000)
    return result


def _run_bob(ctx: ScanContext, result: AnalysisResult) -> bob.BobOutcome:
    settings = ctx.settings
    started = time.perf_counter()
    outcome = bob.BobOutcome(mode=settings.bob_mode, ok=False)
    ctx.log('info', f'Sending summary to Bob ({settings.bob_mode})')
    try:
        prompt = bob.build_prompt(result)
        if settings.bob_mode == 'cli':
            text = bob.run_cli(prompt, settings.bob_cli_command, settings.bob_timeout_s)
        else:
            text = bob.run_http(prompt, settings.bob_api_endpoint or '', settings.bob_api_key, settings.bob_timeout_s)
        payload = bob.parse_response(text)
        outcome.accepted, outcome.rejected = bob.merge(result, payload)
        outcome.ok = True
        ctx.log('info', f'Bob findings merged: {outcome.accepted}, {outcome.rejected} rejected')
    except bob.BobError as exc:
        outcome.error = sanitize_message(str(exc), 500)
        ctx.log('error', f'Bob analysis failed: {outcome.error}. The report contains NOESIS findings only.')
        result.limitations.insert(0, f'IBM Bob ({settings.bob_mode}) failed: {outcome.error}. Findings are from the local engine only.')
    outcome.duration_ms = int((time.perf_counter() - started) * 1000)
    return outcome
