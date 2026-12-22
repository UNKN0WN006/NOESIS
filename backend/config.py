"""Runtime configuration, read once from the environment and validated."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping


class ConfigError(ValueError):
    """Raised with every invalid setting listed, not just the first."""


@dataclass(frozen=True)
class SourceBudget:
    max_files: int
    max_bytes: int
    max_file_bytes: int


# Unauthenticated GitHub API clients get 60 requests per hour; a scan costs
# three requests plus one per downloaded blob.
ANONYMOUS_BUDGET = SourceBudget(max_files=14, max_bytes=420_000, max_file_bytes=120_000)
AUTHENTICATED_BUDGET = SourceBudget(max_files=60, max_bytes=1_500_000, max_file_bytes=200_000)


@dataclass(frozen=True)
class Settings:
    host: str = '127.0.0.1'
    port: int = 8000
    frontend_origins: tuple[str, ...] = ()
    github_token: str | None = field(default=None, repr=False)
    github_api: str = 'https://api.github.com'
    request_timeout_s: float = 15.0
    fetch_concurrency: int = 4
    max_retries: int = 3
    max_rate_limit_wait_s: float = 30.0
    source_budget: SourceBudget = field(default_factory=lambda: ANONYMOUS_BUDGET)
    max_tree_entries: int = 120_000
    data_dir: Path = Path('var')
    scan_ttl_hours: float = 168.0
    max_concurrent_scans: int = 2
    max_stored_scans: int = 500
    parse_cache_max_rows: int = 50_000
    demo_mode: bool = False
    bob_mode: str = 'local'
    bob_cli_command: str = 'bob'
    bob_api_endpoint: str | None = None
    bob_api_key: str | None = field(default=None, repr=False)
    bob_timeout_s: float = 120.0
    export_dir: Path | None = None

    @property
    def database_path(self) -> Path:
        return self.data_dir / 'noesis.sqlite3'

    def public_view(self) -> dict:
        """Settings that are safe to show in the UI. Never includes secrets."""
        budget = self.source_budget
        return {
            'demo_mode': self.demo_mode,
            'bob_mode': 'local' if self.demo_mode else self.bob_mode,
            'github_token_configured': bool(self.github_token) and not self.demo_mode,
            'source_budget': {
                'max_files': budget.max_files,
                'max_bytes': budget.max_bytes,
                'max_file_bytes': budget.max_file_bytes,
            },
            'fetch_concurrency': self.fetch_concurrency,
            'scan_ttl_hours': self.scan_ttl_hours,
        }


_TRUE = {'1', 'true', 'yes', 'on'}
_FALSE = {'0', 'false', 'no', 'off', ''}


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    env = os.environ if env is None else env
    errors: list[str] = []

    def text(name: str, default: str | None = None) -> str | None:
        value = env.get(name)
        if value is None:
            return default
        value = value.strip()
        return value or default

    def integer(name: str, default: int, low: int, high: int) -> int:
        raw = text(name)
        if raw is None:
            return default
        try:
            value = int(raw)
        except ValueError:
            errors.append(f'{name} must be an integer, got {raw!r}')
            return default
        if not low <= value <= high:
            errors.append(f'{name} must be between {low} and {high}, got {value}')
            return default
        return value

    def number(name: str, default: float, low: float, high: float) -> float:
        raw = text(name)
        if raw is None:
            return default
        try:
            value = float(raw)
        except ValueError:
            errors.append(f'{name} must be a number, got {raw!r}')
            return default
        if not low <= value <= high:
            errors.append(f'{name} must be between {low} and {high}, got {value}')
            return default
        return value

    def boolean(name: str, default: bool) -> bool:
        raw = env.get(name)
        if raw is None:
            return default
        lowered = raw.strip().lower()
        if lowered in _TRUE:
            return True
        if lowered in _FALSE:
            return False
        errors.append(f'{name} must be true or false, got {raw!r}')
        return default

    defaults = Settings()
    token = text('GITHUB_TOKEN')
    demo = boolean('NOESIS_DEMO_MODE', False)
    # Demo mode reads a local fixture, so the anonymous API allowance is irrelevant.
    base = AUTHENTICATED_BUDGET if token or demo else ANONYMOUS_BUDGET
    # The legacy NOESIS_SOURCE_* variables override whichever budget applies.
    budget = SourceBudget(
        max_files=integer('NOESIS_SOURCE_MAX_FILES', base.max_files, 1, 2_000),
        max_bytes=integer('NOESIS_SOURCE_MAX_BYTES', base.max_bytes, 16_000, 50_000_000),
        max_file_bytes=integer('NOESIS_SOURCE_FILE_MAX_BYTES', base.max_file_bytes, 4_000, 5_000_000),
    )
    if budget.max_file_bytes > budget.max_bytes:
        errors.append('NOESIS_SOURCE_FILE_MAX_BYTES cannot exceed NOESIS_SOURCE_MAX_BYTES')

    bob_mode = (text('BOB_MODE', 'local') or 'local').lower()
    if bob_mode not in {'local', 'cli', 'http'}:
        errors.append(f'BOB_MODE must be local, cli or http, got {bob_mode!r}')
        bob_mode = 'local'
    bob_endpoint = text('BOB_API_ENDPOINT')
    if bob_mode == 'http' and not bob_endpoint:
        errors.append('BOB_API_ENDPOINT is required when BOB_MODE=http')
    if bob_endpoint and not bob_endpoint.startswith(('https://', 'http://localhost', 'http://127.0.0.1')):
        errors.append('BOB_API_ENDPOINT must use https (plain http is accepted only for localhost)')

    origins = tuple(
        origin.strip().rstrip('/')
        for origin in (text('FRONTEND_ORIGINS', '') or '').split(',')
        if origin.strip()
    )
    for origin in origins:
        if not origin.startswith(('http://', 'https://')):
            errors.append(f'FRONTEND_ORIGINS entry {origin!r} must start with http:// or https://')

    export_dir = text('NOESIS_EXPORT_DIR')
    settings = Settings(
        host=text('HOST', defaults.host) or defaults.host,
        port=integer('PORT', defaults.port, 1, 65_535),
        frontend_origins=origins,
        github_token=token,
        github_api=(text('GITHUB_API_URL', defaults.github_api) or defaults.github_api).rstrip('/'),
        request_timeout_s=number('NOESIS_REQUEST_TIMEOUT', defaults.request_timeout_s, 1, 120),
        fetch_concurrency=integer('NOESIS_FETCH_CONCURRENCY', defaults.fetch_concurrency, 1, 16),
        max_retries=integer('NOESIS_MAX_RETRIES', defaults.max_retries, 0, 8),
        max_rate_limit_wait_s=number('NOESIS_MAX_RATE_LIMIT_WAIT', defaults.max_rate_limit_wait_s, 0, 900),
        source_budget=budget,
        max_tree_entries=integer('NOESIS_MAX_TREE_ENTRIES', defaults.max_tree_entries, 100, 1_000_000),
        data_dir=Path(text('NOESIS_DATA_DIR', str(defaults.data_dir)) or defaults.data_dir),
        scan_ttl_hours=number('NOESIS_SCAN_TTL_HOURS', defaults.scan_ttl_hours, 0.01, 24 * 365),
        max_concurrent_scans=integer('NOESIS_MAX_CONCURRENT_SCANS', defaults.max_concurrent_scans, 1, 32),
        max_stored_scans=integer('NOESIS_MAX_STORED_SCANS', defaults.max_stored_scans, 1, 100_000),
        parse_cache_max_rows=integer('NOESIS_PARSE_CACHE_MAX_ROWS', defaults.parse_cache_max_rows, 0, 5_000_000),
        demo_mode=demo,
        bob_mode=bob_mode,
        bob_cli_command=text('BOB_CLI_COMMAND', defaults.bob_cli_command) or defaults.bob_cli_command,
        bob_api_endpoint=bob_endpoint,
        bob_api_key=text('BOB_API_KEY'),
        bob_timeout_s=number('BOB_TIMEOUT', defaults.bob_timeout_s, 1, 1_800),
        export_dir=Path(export_dir) if export_dir else None,
    )
    if not demo and settings.host not in ('127.0.0.1', '::1', 'localhost'):
        errors.append('Non-demo mode must bind to loopback. Public deployment is fixture-only.')
    if errors:
        raise ConfigError('Invalid configuration:\n  - ' + '\n  - '.join(errors))
    return settings
