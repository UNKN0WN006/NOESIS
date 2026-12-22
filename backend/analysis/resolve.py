"""Map import specifiers to repository paths.

Resolution depends on the importing file's path and on the repository's file
set, so it runs after parsing (whose results are path-independent and
cached). Every resolved edge records how it was resolved:

- exact:  relative import, or absolute Python import from the repository root
- alias:  tsconfig/jsconfig `paths` or `baseUrl`
- suffix: Python absolute import matched by module-path suffix, for projects
          run from a subdirectory (`backend/` importing `analysis.graph`)
"""

from __future__ import annotations

import json
import posixpath
import sys
from dataclasses import dataclass
from typing import Iterable

from .parsers.base import ImportRef

JS_EXTENSIONS = ('.ts', '.tsx', '.js', '.jsx', '.mjs', '.cjs', '.mts', '.cts')
STDLIB = frozenset(getattr(sys, 'stdlib_module_names', ()))
NODE_BUILTINS = frozenset({
    'assert', 'buffer', 'child_process', 'cluster', 'crypto', 'dgram', 'dns', 'events', 'fs', 'http',
    'http2', 'https', 'net', 'os', 'path', 'perf_hooks', 'process', 'querystring', 'readline', 'stream',
    'string_decoder', 'timers', 'tls', 'url', 'util', 'v8', 'vm', 'worker_threads', 'zlib',
})


@dataclass(frozen=True)
class Resolution:
    target: str | None
    resolution: str | None  # exact | alias | suffix | stdlib | external | unresolved
    external: str | None = None


@dataclass(frozen=True)
class AliasConfig:
    directory: str               # where the tsconfig lives ('' for root)
    base_url: str | None         # resolved directory, or None
    paths: tuple[tuple[str, tuple[str, ...]], ...]


def parse_jsonc(text: str) -> object:
    """JSON with comments and trailing commas, as tsconfig allows."""
    out: list[str] = []
    i, n = 0, len(text)
    while i < n:
        char = text[i]
        if char == '"':
            j = i + 1
            while j < n and text[j] != '"':
                j += 2 if text[j] == '\\' else 1
            out.append(text[i:j + 1])
            i = j + 1
        elif text.startswith('//', i):
            end = text.find('\n', i)
            i = n if end < 0 else end
        elif text.startswith('/*', i):
            end = text.find('*/', i + 2)
            i = n if end < 0 else end + 2
        else:
            out.append(char)
            i += 1
    cleaned = ''.join(out)
    # Remove trailing commas before } or ].
    result: list[str] = []
    in_string = False
    for index, char in enumerate(cleaned):
        if char == '"' and (index == 0 or cleaned[index - 1] != '\\'):
            in_string = not in_string
        if char == ',' and not in_string:
            rest = cleaned[index + 1:].lstrip()
            if rest[:1] in ('}', ']'):
                continue
        result.append(char)
    return json.loads(''.join(result))


def alias_config(config_path: str, text: str) -> AliasConfig | None:
    try:
        data = parse_jsonc(text)
    except (ValueError, RecursionError):
        return None
    options = data.get('compilerOptions') if isinstance(data, dict) else None
    if not isinstance(options, dict):
        return None
    directory = posixpath.dirname(config_path)
    base_url = options.get('baseUrl')
    base_dir = posixpath.normpath(posixpath.join(directory, base_url)) if isinstance(base_url, str) else None
    if base_dir == '.':
        base_dir = ''
    raw_paths = options.get('paths') if isinstance(options.get('paths'), dict) else {}
    paths = tuple(
        (pattern, tuple(t for t in targets if isinstance(t, str)))
        for pattern, targets in sorted(raw_paths.items())
        if isinstance(targets, list)
    )
    if base_dir is None and not paths:
        return None
    return AliasConfig(directory, base_dir, paths)


class Resolver:
    def __init__(self, known_paths: Iterable[str], alias_configs: Iterable[AliasConfig] = ()):
        self.known = set(known_paths)
        # Deepest config first so the nearest one wins.
        self.aliases = sorted(alias_configs, key=lambda c: (-c.directory.count('/') - bool(c.directory), c.directory))
        self._python_suffix: dict[str, list[str]] = {}
        for path in sorted(self.known):
            if not path.endswith('.py'):
                continue
            parts = path[:-3].split('/')
            if parts[-1] == '__init__':
                parts = parts[:-1]
            for start in range(len(parts)):
                self._python_suffix.setdefault('.'.join(parts[start:]), []).append(path)

    # Python ------------------------------------------------------------------

    def _python_module(self, dotted: str, source: str, allow_suffix: bool) -> tuple[str | None, str | None]:
        stem = dotted.replace('.', '/')
        for candidate in (f'{stem}.py', f'{stem}/__init__.py'):
            if candidate in self.known:
                return candidate, 'exact'
        if not allow_suffix:
            return None, None
        candidates = self._python_suffix.get(dotted)
        if not candidates:
            return None, None
        source_dir = posixpath.dirname(source)

        def shared(candidate: str) -> int:
            candidate_dir = posixpath.dirname(candidate)
            if not source_dir or not candidate_dir:
                return 0
            common = posixpath.commonpath([source_dir, candidate_dir])
            return len(common.split('/')) if common else 0

        best = min(candidates, key=lambda c: (-shared(c), c.count('/'), c))
        return best, 'suffix'

    def resolve_python(self, source: str, ref: ImportRef) -> list[Resolution]:
        specifier = ref.specifier
        level = len(specifier) - len(specifier.lstrip('.'))
        module = specifier[level:]
        if level:
            base = posixpath.dirname(source)
            for _ in range(level - 1):
                base = posixpath.dirname(base)
            prefix = f'{base}/' if base else ''
            stem = f'{prefix}{module.replace(".", "/")}' if module else base
            results: list[Resolution] = []
            unmatched = False
            for name in ref.names or ():
                sub = f'{stem}/{name}' if stem else name
                found = next((c for c in (f'{sub}.py', f'{sub}/__init__.py') if c in self.known), None)
                if found:
                    results.append(Resolution(found, 'exact'))
                else:
                    unmatched = True
            if unmatched or not ref.names:
                own = next((c for c in (f'{stem}.py', f'{stem}/__init__.py') if stem and c in self.known), None)
                if own is None and not stem and '__init__.py' in self.known:
                    own = '__init__.py'
                if own:
                    results.append(Resolution(own, 'exact'))
            return results or [Resolution(None, 'unresolved')]

        top = module.split('.')[0]
        # A local `logging.py` must not capture `import logging`.
        allow_suffix = top not in STDLIB
        results = []
        for name in ref.names or ():
            target, how = self._python_module(f'{module}.{name}', source, allow_suffix)
            if target:
                results.append(Resolution(target, how))
        if not results or len(results) < len(ref.names or ()):
            target, how = self._python_module(module, source, allow_suffix)
            if target:
                results.append(Resolution(target, how))
        if results:
            return results
        if top in STDLIB:
            return [Resolution(None, 'stdlib', top)]
        return [Resolution(None, 'external', top)]

    # JavaScript / TypeScript ------------------------------------------------

    def _js_candidates(self, base: str) -> str | None:
        base = posixpath.normpath(base)
        if base.startswith('..'):
            return None
        if base in self.known:
            return base
        stem, extension = posixpath.splitext(base)
        if extension in ('.js', '.jsx', '.mjs', '.cjs'):
            # TypeScript ESM: `import './x.js'` refers to x.ts.
            for replacement in ('.ts', '.tsx', '.mts', '.cts'):
                if stem + replacement in self.known:
                    return stem + replacement
        for ext in JS_EXTENSIONS:
            if base + ext in self.known:
                return base + ext
        for ext in JS_EXTENSIONS:
            candidate = f'{base}/index{ext}'
            if candidate in self.known:
                return candidate
        return None

    def resolve_js(self, source: str, ref: ImportRef) -> list[Resolution]:
        specifier = ref.specifier
        if specifier.startswith(('./', '../')) or specifier in ('.', '..'):
            target = self._js_candidates(posixpath.join(posixpath.dirname(source), specifier))
            return [Resolution(target, 'exact')] if target else [Resolution(None, 'unresolved')]
        if specifier.startswith('/'):
            return [Resolution(None, 'unresolved')]
        for config in self.aliases:
            if config.directory and not source.startswith(config.directory + '/'):
                continue
            for pattern, targets in config.paths:
                head, star, tail = pattern.partition('*')
                if star:
                    if not (specifier.startswith(head) and specifier.endswith(tail) and len(specifier) >= len(head) + len(tail)):
                        continue
                    captured = specifier[len(head):len(specifier) - len(tail)]
                elif specifier != pattern:
                    continue
                else:
                    captured = ''
                root = config.base_url if config.base_url is not None else config.directory
                for target in targets:
                    replaced = target.replace('*', captured, 1)
                    found = self._js_candidates(posixpath.join(root, replaced) if root else replaced)
                    if found:
                        return [Resolution(found, 'alias')]
            if config.base_url is not None:
                found = self._js_candidates(posixpath.join(config.base_url, specifier) if config.base_url else specifier)
                if found:
                    return [Resolution(found, 'alias')]
            break  # only the nearest config applies
        name = specifier.removeprefix('node:')
        package = '/'.join(name.split('/')[:2]) if name.startswith('@') else name.split('/')[0]
        if specifier.startswith('node:') or package in NODE_BUILTINS:
            return [Resolution(None, 'stdlib', package)]
        return [Resolution(None, 'external', package)]

    def resolve(self, source: str, language: str, ref: ImportRef) -> list[Resolution]:
        if language == 'Python':
            return self.resolve_python(source, ref)
        if language in ('JavaScript', 'TypeScript'):
            return self.resolve_js(source, ref)
        return [Resolution(None, 'unresolved')]
