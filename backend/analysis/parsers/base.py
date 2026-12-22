"""Parser output. A ParseResult depends only on file content and language,
never on the file's path, so it can be cached by blob SHA."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any

# Bump when parser output changes shape or meaning; cached results with an
# older version are ignored.
PARSER_VERSION = 4
MAX_SIGNALS_PER_CATEGORY = 8


@dataclass(frozen=True)
class ImportRef:
    specifier: str
    line: int
    kind: str  # static | from | dynamic | require | type | reexport | side-effect
    names: tuple[str, ...] = ()


@dataclass(frozen=True)
class Symbol:
    name: str
    kind: str  # function | class | method | variable | type
    line: int
    end_line: int | None = None
    exported: bool = False


@dataclass(frozen=True)
class RouteDecl:
    method: str
    path: str | None
    line: int
    handler: str | None = None


@dataclass(frozen=True)
class Signal:
    category: str
    title: str
    line: int
    snippet: str  # already sanitised
    severity: str
    confidence: str
    method: str  # ast | lexer | pattern
    rule: str


@dataclass
class ParseResult:
    language: str
    parser: str
    ok: bool = True
    error: str | None = None
    line_count: int = 0
    imports: list[ImportRef] = field(default_factory=list)
    symbols: list[Symbol] = field(default_factory=list)
    routes: list[RouteDecl] = field(default_factory=list)
    signals: list[Signal] = field(default_factory=list)
    signals_dropped: int = 0
    parser_version: int = PARSER_VERSION

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> 'ParseResult':
        return cls(
            language=data['language'],
            parser=data['parser'],
            ok=data['ok'],
            error=data.get('error'),
            line_count=data.get('line_count', 0),
            imports=[ImportRef(i['specifier'], i['line'], i['kind'], tuple(i.get('names', ()))) for i in data.get('imports', [])],
            symbols=[Symbol(**s) for s in data.get('symbols', [])],
            routes=[RouteDecl(**r) for r in data.get('routes', [])],
            signals=[Signal(**s) for s in data.get('signals', [])],
            signals_dropped=data.get('signals_dropped', 0),
            parser_version=data.get('parser_version', 0),
        )


class SignalSink:
    """Collects signals with a per-category cap and de-duplication by (line, rule)."""

    def __init__(self, lines: list[str], method: str):
        self._lines = lines
        self._method = method
        self._seen: set[tuple[int, str]] = set()
        self._per_category: dict[str, int] = {}
        self.signals: list[Signal] = []
        self.dropped = 0

    def line_text(self, line: int) -> str:
        return self._lines[line - 1] if 0 < line <= len(self._lines) else ''

    def add(self, category: str, title: str, line: int, severity: str, confidence: str, rule: str, snippet: str | None = None) -> None:
        from ..evidence.redact import sanitize_snippet

        key = (line, rule)
        if key in self._seen:
            return
        self._seen.add(key)
        if self._per_category.get(category, 0) >= MAX_SIGNALS_PER_CATEGORY:
            self.dropped += 1
            return
        self._per_category[category] = self._per_category.get(category, 0) + 1
        text = snippet if snippet is not None else self.line_text(line)
        self.signals.append(Signal(category, title, line, sanitize_snippet(text), severity, confidence, self._method, rule))
