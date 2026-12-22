"""Deterministic synthetic inputs for the benchmarks.

Module graphs imitate a package-structured codebase: modules live in
packages of 25, import mostly within their package and from lower-numbered
packages, with about 1% of edges pointing back up to create cycles.
"""

from __future__ import annotations

import random

SEED = 0xC0FFEE


def module_name(index: int) -> str:
    return f'pkg{index // 25:04d}/mod{index:06d}.py'


def module_graph(n: int, out_degree: int = 4, back_edge_rate: float = 0.01, seed: int = SEED) -> tuple[list[str], list[tuple[str, str]]]:
    rng = random.Random(seed + n)
    names = [module_name(i) for i in range(n)]
    edges: set[tuple[int, int]] = set()
    for i in range(1, n):
        package_start = (i // 25) * 25
        for _ in range(rng.randint(1, out_degree * 2 - 1)):
            if rng.random() < 0.6 and i > package_start:
                target = rng.randrange(package_start, i)
            else:
                target = rng.randrange(0, i)
            edges.add((i, target))
        if rng.random() < back_edge_rate:
            edges.add((rng.randrange(0, i), i))
    return names, [(names[a], names[b]) for a, b in sorted(edges)]


def search_documents(n_files: int, seed: int = SEED):
    from backend.analysis.indexing.search import Document

    rng = random.Random(seed)
    verbs = ['get', 'set', 'load', 'save', 'parse', 'render', 'build', 'resolve', 'fetch', 'validate', 'handle', 'create']
    nouns = ['user', 'item', 'order', 'session', 'token', 'config', 'graph', 'node', 'edge', 'report', 'invoice', 'account']
    docs = []
    for i in range(n_files):
        path = module_name(i)
        docs.append(Document('file', path, 0, path.rsplit('/', 1)[-1], 'core', 'Python', ''))
        for j in range(5):
            name = f'{rng.choice(verbs)}{rng.choice(nouns).title()}{rng.choice(nouns).title()}'
            docs.append(Document('symbol', path, 10 + j * 7, name, 'function', 'Python', ''))
    return docs


def python_repository(n_files: int, seed: int = SEED) -> dict[str, str]:
    """Source files for a cold/warm pipeline run."""
    rng = random.Random(seed)
    files: dict[str, str] = {}
    for i in range(n_files):
        package = f'app/pkg{i // 20:03d}'
        lines = ['import os', 'import json']
        for _ in range(rng.randint(1, 4)):
            j = rng.randrange(0, max(1, i))
            lines.append(f'from app.pkg{j // 20:03d} import mod{j:04d}')
        lines += ['', '']
        for k in range(rng.randint(3, 12)):
            lines.append(f'def handler_{k}(request):')
            lines.append(f'    value = request.get("field_{k}")')
            if rng.random() < 0.05:
                lines.append('    cursor.execute(f"SELECT * FROM t WHERE id = {value}")')
            lines.append(f'    return json.dumps({{"k": {k}, "v": value}})')
            lines.append('')
        files[f'{package}/mod{i:04d}.py'] = '\n'.join(lines) + '\n'
        files.setdefault(f'{package}/__init__.py', '')
    return files
