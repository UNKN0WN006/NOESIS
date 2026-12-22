"""Choose which source files to inspect under a request and byte budget.

The problem is a budgeted maximum-coverage selection: files have a review
value, a download cost (bytes, one request) and overlap with each other
(twenty migrations in one directory tell us less than twenty files spread
across the codebase). Exact solutions are knapsack-hard and pointless for a
heuristic value; a lazy greedy over a max-heap is deterministic,
and handles diminishing per-directory value. With r stale reinsertions,
heap work is O((n + r) log n); r may grow with the selection budget.
"""

from __future__ import annotations

import heapq
import posixpath
from dataclasses import dataclass, field

from ..config import SourceBudget
from .classify import (
    PARSED_LANGUAGES, RESOLUTION_CONFIG_FILES, is_entry_candidate, is_generated, is_sensitive_path,
    language_of, role_of,
)

# Each further file taken from the same directory keeps this share of value.
DIRECTORY_DECAY_PERCENT = 85
LARGE_FILE_BYTES = 64_000
MAX_RESOLUTION_CONFIGS = 8


@dataclass(frozen=True)
class Candidate:
    path: str
    sha: str
    size: int
    language: str | None
    role: str
    value: int
    reasons: tuple[str, ...]


@dataclass
class Selection:
    """`fetch` and `cached` together are the inspected set. The cache decides
    only which of them need a download, never which files are chosen, so two
    scans of one commit inspect the same files whatever the cache holds."""

    fetch: list[Candidate] = field(default_factory=list)
    cached: list[Candidate] = field(default_factory=list)
    resolution_configs: list[Candidate] = field(default_factory=list)
    considered: int = 0
    skipped_budget: int = 0
    skipped_oversize: int = 0
    duplicates: int = 0

    @property
    def fetch_bytes(self) -> int:
        return sum(candidate.size for candidate in self.fetch)

    @property
    def inspected_bytes(self) -> int:
        return self.fetch_bytes + sum(candidate.size for candidate in self.cached)


def base_value(path: str, size: int) -> tuple[int, tuple[str, ...]]:
    """Integer review value for one file. Weights are documented in ALGORITHMS.md."""
    value = 10
    reasons: list[str] = []
    role = role_of(path)
    if is_entry_candidate(path):
        value += 90
        reasons.append('entry')
    if is_sensitive_path(path):
        value += 60
        reasons.append('sensitive-path')
    if role in ('auth', 'admin'):
        value += 55
        reasons.append(f'role:{role}')
    elif role in ('api', 'database', 'external'):
        value += 40
        reasons.append(f'role:{role}')
    elif role == 'tests':
        value -= 40
    if language_of(path) in PARSED_LANGUAGES:
        # Parsed files contribute import edges to the graph.
        value += 25
        reasons.append('parser')
    if size > LARGE_FILE_BYTES:
        value -= (size - LARGE_FILE_BYTES) // 8_192
    return max(value, 1), tuple(reasons)


def select_sources(entries: list[dict], budget: SourceBudget, cached: set[tuple[str, str]] | frozenset = frozenset()) -> Selection:
    """`cached` holds (blob SHA, language) pairs with a reusable parse result."""
    selection = Selection()
    heap: list[tuple[int, str, int, Candidate]] = []
    configs: list[Candidate] = []

    for entry in entries:
        path = entry['path']
        size = int(entry.get('size') or 0)
        sha = entry.get('sha') or ''
        if not sha:
            continue
        base = posixpath.basename(path)
        if base in RESOLUTION_CONFIG_FILES and 0 < size <= LARGE_FILE_BYTES:
            configs.append(Candidate(path, sha, size, None, 'config', 0, ('resolution-config',)))
            continue
        language = language_of(path)
        if language is None or is_generated(path) or size <= 0:
            continue
        selection.considered += 1
        if size > budget.max_file_bytes:
            selection.skipped_oversize += 1
            continue
        value, reasons = base_value(path, size)
        candidate = Candidate(path, sha, size, language, role_of(path), value, reasons)
        # Ties break on path so the selection never depends on input order.
        heapq.heappush(heap, (-value, path, 0, candidate))

    # Shallow configs first: the root tsconfig governs the most files.
    configs.sort(key=lambda c: (c.path.count('/'), c.path))
    seen_shas: set[tuple[str, str | None]] = set()
    remaining_files = budget.max_files
    remaining_bytes = budget.max_bytes
    for config in configs[:MAX_RESOLUTION_CONFIGS]:
        # Configs are small and not parse-cached; they always cost a request.
        if remaining_files > 0 and config.size <= remaining_bytes:
            selection.resolution_configs.append(config)
            remaining_files -= 1
            remaining_bytes -= config.size

    taken_per_directory: dict[str, int] = {}
    while heap and remaining_files > 0:
        negative_value, path, stale_count, candidate = heapq.heappop(heap)
        directory = posixpath.dirname(path)
        taken = taken_per_directory.get(directory, 0)
        if taken != stale_count:
            # Lazy update: values only decrease, so re-inserting with the
            # current value preserves the greedy order.
            current = candidate.value * DIRECTORY_DECAY_PERCENT ** taken // 100 ** taken
            heapq.heappush(heap, (-max(current, 1), path, taken, candidate))
            continue
        if candidate.size > remaining_bytes:
            selection.skipped_budget += 1
            continue
        if (candidate.sha, candidate.language) in cached:
            selection.cached.append(candidate)
        else:
            selection.fetch.append(candidate)
        remaining_files -= 1
        remaining_bytes -= candidate.size
        key = (candidate.sha, candidate.language)
        if key in seen_shas:
            selection.duplicates += 1
        seen_shas.add(key)
        taken_per_directory[directory] = taken + 1

    selection.skipped_budget += len(heap)
    selection.fetch.sort(key=lambda c: c.path)
    selection.cached.sort(key=lambda c: c.path)
    return selection
