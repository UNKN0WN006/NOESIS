"""An offline stand-in for the four GitHub REST endpoints NOESIS uses.

Used by demo mode and by the test suite. Blob and tree SHAs are computed the
way git computes them, so cache behaviour matches a real repository.
"""

from __future__ import annotations

import base64
import hashlib
import json
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping
from urllib.parse import urlsplit

from .transport import HttpResponse, TransportError


def git_blob_sha(content: bytes) -> str:
    return hashlib.sha1(b'blob %d\0' % len(content) + content).hexdigest()


@dataclass
class FixtureRepo:
    refs: dict[str, dict[str, bytes]]  # ref -> path -> content
    default_branch: str = 'main'
    description: str = ''
    private: bool = False


@dataclass
class FixtureTransport:
    api_base: str
    repos: dict[tuple[str, str], FixtureRepo]
    # Optional hook: return a response to override the fixture for one request.
    intercept: Callable[[str, int], HttpResponse | None] | None = None
    truncate_trees: bool = False
    requests: list[str] = field(default_factory=list)
    record_requests: bool = True
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)
    _blobs: dict[int, dict[str, bytes]] = field(default_factory=dict, repr=False)

    def _blob_index(self, repo: FixtureRepo) -> dict[str, bytes]:
        key = id(repo)
        with self._lock:
            if key not in self._blobs:
                self._blobs[key] = _index_blobs(repo)
            return self._blobs[key]

    @classmethod
    def from_directory(cls, api_base: str, root: Path) -> 'FixtureTransport':
        """root/<owner>/<repo>/<ref>/... ; a `.fixture.json` beside the refs may set metadata."""
        repos: dict[tuple[str, str], FixtureRepo] = {}
        for owner_dir in sorted(p for p in root.iterdir() if p.is_dir()):
            for repo_dir in sorted(p for p in owner_dir.iterdir() if p.is_dir()):
                meta = {}
                meta_file = repo_dir / '.fixture.json'
                if meta_file.exists():
                    meta = json.loads(meta_file.read_text())
                refs: dict[str, dict[str, bytes]] = {}
                for ref_dir in sorted(p for p in repo_dir.iterdir() if p.is_dir()):
                    files = {}
                    for file in sorted(ref_dir.rglob('*')):
                        if file.is_file():
                            files[file.relative_to(ref_dir).as_posix()] = file.read_bytes()
                    refs[ref_dir.name] = files
                repos[(owner_dir.name, repo_dir.name)] = FixtureRepo(
                    refs=refs,
                    default_branch=meta.get('default_branch', 'main'),
                    description=meta.get('description', ''),
                )
        return cls(api_base=api_base.rstrip('/'), repos=repos)

    def get(self, url: str, headers: Mapping[str, str], timeout: float, max_bytes: int) -> HttpResponse:
        with self._lock:
            if self.record_requests:
                self.requests.append(url)
                attempt = sum(1 for seen in self.requests if seen == url)
            else:
                attempt = 1
        if self.intercept is not None:
            override = self.intercept(url, attempt)
            if override is not None:
                if isinstance(override, Exception):
                    raise override
                return override
        response = self._route(url)
        if len(response.body) > max_bytes:
            raise TransportError('fixture response exceeds limit')
        return response

    def _route(self, url: str) -> HttpResponse:
        parts = urlsplit(url)
        prefix = urlsplit(self.api_base).path.rstrip('/')
        path = parts.path[len(prefix):] if parts.path.startswith(prefix) else parts.path
        segments = [segment for segment in path.split('/') if segment]
        if len(segments) < 3 or segments[0] != 'repos':
            return _json(404, {'message': 'Not Found'})
        repo = self.repos.get((segments[1], segments[2]))
        if repo is None:
            return _json(404, {'message': 'Not Found'})
        rest = segments[3:]
        if not rest:
            return _json(200, {
                'default_branch': repo.default_branch,
                'private': repo.private,
                'description': repo.description,
                'language': None,
            })
        if rest[0] == 'commits' and len(rest) >= 2:
            ref = '/'.join(rest[1:])
            files = repo.refs.get(ref)
            if files is None:
                files = next((f for r, f in repo.refs.items() if _commit_sha(r, f) == ref), None)
                if files is None:
                    return _json(422, {'message': f'No commit found for SHA: {ref}'})
            if not files:
                return _json(409, {'message': 'Git Repository is empty.'})
            tree_sha = _tree_sha(files)
            return _json(200, {'sha': _commit_sha(ref, files), 'commit': {'tree': {'sha': tree_sha}}})
        if rest[:2] == ['git', 'trees'] and len(rest) == 3:
            for files in repo.refs.values():
                if _tree_sha(files) == rest[2]:
                    return _json(200, {'sha': rest[2], 'tree': _tree_entries(files), 'truncated': self.truncate_trees})
            return _json(404, {'message': 'Not Found'})
        if rest[:2] == ['git', 'blobs'] and len(rest) == 3:
            content = self._blob_index(repo).get(rest[2])
            if content is None:
                return _json(404, {'message': 'Not Found'})
            return _json(200, {
                'sha': rest[2],
                'size': len(content),
                'encoding': 'base64',
                'content': base64.encodebytes(content).decode('ascii'),
            })
        return _json(404, {'message': 'Not Found'})


def _index_blobs(repo: FixtureRepo) -> dict[str, bytes]:
    return {git_blob_sha(content): content for files in repo.refs.values() for content in files.values()}


def _json(status: int, payload: object) -> HttpResponse:
    return HttpResponse(status=status, body=json.dumps(payload).encode(), headers={'content-type': 'application/json'})


def _tree_entries(files: dict[str, bytes]) -> list[dict]:
    entries: list[dict] = []
    directories: set[str] = set()
    for path in files:
        parts = path.split('/')
        for depth in range(1, len(parts)):
            directories.add('/'.join(parts[:depth]))
    for directory in sorted(directories):
        entries.append({'path': directory, 'type': 'tree', 'mode': '040000', 'sha': hashlib.sha1(directory.encode()).hexdigest()})
    for path, content in sorted(files.items()):
        entries.append({'path': path, 'type': 'blob', 'mode': '100644', 'sha': git_blob_sha(content), 'size': len(content)})
    return sorted(entries, key=lambda entry: entry['path'])


def _tree_sha(files: dict[str, bytes]) -> str:
    digest = hashlib.sha1()
    for path, content in sorted(files.items()):
        digest.update(f'{path}\0{git_blob_sha(content)}\n'.encode())
    return digest.hexdigest()


def _commit_sha(ref: str, files: dict[str, bytes]) -> str:
    return hashlib.sha1(f'commit:{_tree_sha(files)}'.encode()).hexdigest()
