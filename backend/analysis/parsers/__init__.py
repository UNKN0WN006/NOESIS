"""Parser dispatch. `parse_source` is pure: same content and language, same result."""

from __future__ import annotations

import time

from .base import PARSER_VERSION, ImportRef, ParseResult, RouteDecl, Signal, Symbol
from .javascript import parse_javascript
from .patterns import scan_patterns
from .python_ast import parse_python

__all__ = ['PARSER_VERSION', 'ImportRef', 'ParseResult', 'RouteDecl', 'Signal', 'Symbol', 'parse_source', 'parser_for']


def parser_for(language: str) -> str:
    if language == 'Python':
        return 'python-ast'
    if language in ('JavaScript', 'TypeScript'):
        return 'js-lexer'
    return 'pattern'


def parse_source(content: str, language: str) -> tuple[ParseResult, float]:
    """Return the parse result and the wall time spent, in milliseconds."""
    started = time.perf_counter()
    if '\x00' in content[:8192]:
        result = ParseResult(language, parser_for(language), ok=False, error='Binary content', line_count=0)
    elif language == 'Python':
        result = parse_python(content)
    elif language in ('JavaScript', 'TypeScript'):
        result = parse_javascript(content, language)
    else:
        result = scan_patterns(content, language)
    return result, (time.perf_counter() - started) * 1000
