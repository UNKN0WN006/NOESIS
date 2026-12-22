"""SQLite store for scan sessions, logs and the parse cache.

One connection guarded by a lock. Writes are small (progress updates, log
lines, one result blob per scan) and the API serves a handful of users, so
serialising access is simpler than a pool and measurably fast enough
(BENCHMARKS.md). WAL mode lets readers proceed while a result is written.

Raw repository content is never stored. The parse cache holds parser output,
whose snippets are already redacted.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
import zlib
from pathlib import Path
from typing import Any, Iterable

SCHEMA_VERSION = 2

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS scans (
    id TEXT PRIMARY KEY,
    repo_url TEXT NOT NULL,
    ref TEXT,
    commit_sha TEXT,
    status TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT '',
    progress INTEGER NOT NULL DEFAULT 0,
    demo INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    updated_at REAL NOT NULL,
    finished_at REAL,
    error TEXT,
    stats TEXT NOT NULL DEFAULT '{}',
    score INTEGER,
    result BLOB
);
CREATE INDEX IF NOT EXISTS scans_repo ON scans (repo_url, created_at DESC);
CREATE INDEX IF NOT EXISTS scans_created ON scans (created_at);
CREATE TABLE IF NOT EXISTS scan_logs (
    scan_id TEXT NOT NULL REFERENCES scans(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    ts REAL NOT NULL,
    level TEXT NOT NULL,
    message TEXT NOT NULL,
    PRIMARY KEY (scan_id, seq)
);
CREATE TABLE IF NOT EXISTS parse_cache (
    blob_sha TEXT NOT NULL,
    language TEXT NOT NULL,
    parser_version INTEGER NOT NULL,
    result BLOB NOT NULL,
    created_at REAL NOT NULL,
    used_at REAL NOT NULL,
    PRIMARY KEY (blob_sha, language, parser_version)
);
CREATE INDEX IF NOT EXISTS parse_cache_used ON parse_cache (used_at);
"""


def _pack(value: Any) -> bytes:
    return zlib.compress(json.dumps(value, separators=(',', ':')).encode(), 6)


def _unpack(blob: bytes) -> Any:
    return json.loads(zlib.decompress(blob))


class Store:
    def __init__(self, path: Path | str, clock=time.time):
        self._clock = clock
        if str(path) != ':memory:':
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.execute('PRAGMA journal_mode=WAL')
            self._db.execute('PRAGMA foreign_keys=ON')
            self._db.execute('PRAGMA synchronous=NORMAL')
            self._db.executescript(_SCHEMA)
            row = self._db.execute("SELECT value FROM meta WHERE key='schema_version'").fetchone()
            if row is None:
                self._db.execute("INSERT INTO meta VALUES ('schema_version', ?)", (str(SCHEMA_VERSION),))
            elif int(row['value']) != SCHEMA_VERSION:
                # Cached data from another schema is disposable; scans are not migrated.
                self._db.executescript('DELETE FROM parse_cache; DELETE FROM scan_logs; DELETE FROM scans;')
                self._db.execute("UPDATE meta SET value=? WHERE key='schema_version'", (str(SCHEMA_VERSION),))

    def close(self) -> None:
        with self._lock:
            self._db.close()

    def _execute(self, sql: str, params: Iterable[Any] = ()) -> sqlite3.Cursor:
        with self._lock:
            return self._db.execute(sql, tuple(params))

    # Scans -------------------------------------------------------------------

    def create_scan(self, scan_id: str, repo_url: str, ref: str | None, demo: bool) -> None:
        now = self._clock()
        self._execute(
            'INSERT INTO scans (id, repo_url, ref, status, stage, progress, demo, created_at, updated_at) '
            "VALUES (?, ?, ?, 'queued', 'Queued', 0, ?, ?, ?)",
            (scan_id, repo_url, ref, int(demo), now, now),
        )

    def update_scan(self, scan_id: str, **fields: Any) -> None:
        allowed = {'status', 'stage', 'progress', 'commit_sha', 'error', 'stats', 'score', 'finished_at'}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f'unknown scan fields: {sorted(unknown)}')
        if 'stats' in fields:
            fields['stats'] = json.dumps(fields['stats'], sort_keys=True)
        fields['updated_at'] = self._clock()
        columns = ', '.join(f'{name}=?' for name in fields)
        self._execute(f'UPDATE scans SET {columns} WHERE id=?', (*fields.values(), scan_id))

    def finish_scan(self, scan_id: str, status: str, result: dict | None = None, error: str | None = None, stats: dict | None = None) -> None:
        now = self._clock()
        self._execute(
            "UPDATE scans SET status=?, progress=CASE WHEN ?='completed' THEN 100 ELSE progress END, stage=?, "
            'finished_at=?, updated_at=?, error=?, result=?, score=?, commit_sha=COALESCE(?, commit_sha), '
            'stats=COALESCE(?, stats) WHERE id=?',
            (
                status, status, {'completed': 'Complete', 'failed': 'Failed', 'cancelled': 'Cancelled'}[status],
                now, now, error, _pack(result) if result is not None else None,
                result.get('score') if result else None, result.get('commit_sha') if result else None,
                json.dumps(stats, sort_keys=True) if stats is not None else None, scan_id,
            ),
        )

    def get_scan(self, scan_id: str) -> dict[str, Any] | None:
        row = self._execute(
            'SELECT id, repo_url, ref, commit_sha, status, stage, progress, demo, created_at, updated_at, '
            'finished_at, error, stats, score FROM scans WHERE id=?', (scan_id,)
        ).fetchone()
        if row is None:
            return None
        data = dict(row)
        data['stats'] = json.loads(data['stats'] or '{}')
        data['demo'] = bool(data['demo'])
        return data

    def get_result(self, scan_id: str) -> dict[str, Any] | None:
        row = self._execute('SELECT result FROM scans WHERE id=?', (scan_id,)).fetchone()
        return _unpack(row['result']) if row and row['result'] else None

    def list_scans(self, repo_url: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        columns = 'id, repo_url, ref, commit_sha, status, demo, created_at, finished_at, score, error'
        if repo_url:
            rows = self._execute(f'SELECT {columns} FROM scans WHERE repo_url=? ORDER BY created_at DESC, id LIMIT ?', (repo_url, limit))
        else:
            rows = self._execute(f'SELECT {columns} FROM scans ORDER BY created_at DESC, id LIMIT ?', (limit,))
        out = []
        for row in rows.fetchall():
            data = dict(row)
            data['demo'] = bool(data['demo'])
            out.append(data)
        return out

    def recover_interrupted(self) -> int:
        """Scans left queued/running by a previous process cannot resume."""
        now = self._clock()
        cursor = self._execute(
            "UPDATE scans SET status='failed', stage='Failed', error='Interrupted: the backend restarted during this scan', "
            "finished_at=?, updated_at=? WHERE status IN ('queued', 'running')",
            (now, now),
        )
        return cursor.rowcount

    def purge(self, ttl_seconds: float, max_scans: int, cache_max_rows: int) -> dict[str, int]:
        now = self._clock()
        terminal = "status IN ('completed', 'failed', 'cancelled')"
        expired = self._execute(f'DELETE FROM scans WHERE {terminal} AND created_at < ?', (now - ttl_seconds,)).rowcount
        overflow = self._execute(
            f'DELETE FROM scans WHERE {terminal} AND id NOT IN (SELECT id FROM scans ORDER BY created_at DESC LIMIT ?)',
            (max_scans,),
        ).rowcount
        evicted = self._execute(
            'DELETE FROM parse_cache WHERE rowid NOT IN (SELECT rowid FROM parse_cache ORDER BY used_at DESC LIMIT ?)',
            (cache_max_rows,),
        ).rowcount
        return {'expired': expired, 'overflow': overflow, 'cache_evicted': evicted}

    # Logs --------------------------------------------------------------------

    def append_log(self, scan_id: str, level: str, message: str) -> None:
        with self._lock:
            self._db.execute(
                'INSERT INTO scan_logs (scan_id, seq, ts, level, message) '
                'VALUES (?, (SELECT COALESCE(MAX(seq), 0) + 1 FROM scan_logs WHERE scan_id=?), ?, ?, ?)',
                (scan_id, scan_id, self._clock(), level, message),
            )

    def logs(self, scan_id: str, after: int = 0) -> list[dict[str, Any]]:
        rows = self._execute('SELECT seq, ts, level, message FROM scan_logs WHERE scan_id=? AND seq>? ORDER BY seq', (scan_id, after))
        return [dict(row) for row in rows.fetchall()]

    # Parse cache ---------------------------------------------------------------

    def cached_keys(self, shas: Iterable[str], parser_version: int) -> set[tuple[str, str]]:
        """(blob SHA, language) pairs among these SHAs with a current parse result."""
        wanted = sorted(set(shas))
        found: set[tuple[str, str]] = set()
        for start in range(0, len(wanted), 500):
            chunk = wanted[start:start + 500]
            placeholders = ','.join('?' * len(chunk))
            rows = self._execute(
                f'SELECT blob_sha, language FROM parse_cache WHERE parser_version=? AND blob_sha IN ({placeholders})',
                (parser_version, *chunk),
            )
            found.update((row['blob_sha'], row['language']) for row in rows.fetchall())
        return found

    def get_parse(self, blob_sha: str, language: str, parser_version: int) -> dict | None:
        row = self._execute(
            'SELECT result FROM parse_cache WHERE blob_sha=? AND language=? AND parser_version=?',
            (blob_sha, language, parser_version),
        ).fetchone()
        if row is None:
            return None
        self._execute(
            'UPDATE parse_cache SET used_at=? WHERE blob_sha=? AND language=? AND parser_version=?',
            (self._clock(), blob_sha, language, parser_version),
        )
        return _unpack(row['result'])

    def put_parse(self, blob_sha: str, language: str, parser_version: int, result: dict) -> None:
        now = self._clock()
        self._execute(
            'INSERT OR REPLACE INTO parse_cache (blob_sha, language, parser_version, result, created_at, used_at) '
            'VALUES (?, ?, ?, ?, ?, ?)',
            (blob_sha, language, parser_version, _pack(result), now, now),
        )

    def cache_stats(self) -> dict[str, int]:
        row = self._execute('SELECT COUNT(*) AS rows, COALESCE(SUM(LENGTH(result)), 0) AS bytes FROM parse_cache').fetchone()
        return {'rows': row['rows'], 'bytes': row['bytes']}
