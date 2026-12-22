"""Inverted index over paths, symbols, routes and evidence for one scan.

Workload: a few thousand to a few hundred thousand short documents, queried
interactively with prefix terms ("auth", "getUs") and filters. An inverted
index with a sorted vocabulary answers a prefix term with two binary searches
plus a union of posting lists, instead of a substring test against every
document. BENCHMARKS.md compares both on the same data.

Query syntax: whitespace-separated terms, all must match (AND). Filters:
`kind:file|symbol|route|evidence`, `cat:<evidence category>`,
`lang:<language>`, `path:<prefix>`. Terms shorter than two characters only
match whole tokens, to keep the union of postings small.
"""

from __future__ import annotations

import bisect
import re
from dataclasses import dataclass
from typing import Any, Iterable

_WORD_RE = re.compile(r'[A-Z]+(?=[A-Z][a-z])|[A-Z]?[a-z]+|[A-Z]+|\d+')
_SPLIT_RE = re.compile(r'[^A-Za-z0-9]+')
KIND_RANK = {'symbol': 0, 'route': 1, 'file': 2, 'evidence': 3}


def tokens(text: str) -> set[str]:
    """`src/api/getUserById.ts` -> {src, api, getuserbyid, get, user, by, id, ts}."""
    out: set[str] = set()
    for part in _SPLIT_RE.split(text):
        if not part:
            continue
        out.add(part.lower())
        out.update(word.lower() for word in _WORD_RE.findall(part))
    return out


@dataclass(frozen=True)
class Document:
    kind: str
    path: str
    line: int
    title: str
    detail: str
    language: str
    category: str


class SearchIndex:
    def __init__(self, documents: Iterable[Document]):
        # Sorting documents first means posting lists are built in ascending
        # id order and every result list is reproducible.
        self.documents: list[Document] = sorted(documents, key=lambda d: (KIND_RANK[d.kind], d.path, d.line, d.title))
        # Two posting maps so a match in the name outranks a match in the path.
        title_postings: dict[str, list[int]] = {}
        body_postings: dict[str, list[int]] = {}
        for doc_id, document in enumerate(self.documents):
            title_tokens = tokens(document.title)
            for token in title_tokens:
                title_postings.setdefault(token, []).append(doc_id)
            for token in tokens(f'{document.path} {document.detail}') - title_tokens:
                body_postings.setdefault(token, []).append(doc_id)
        self.title_postings = title_postings
        self.body_postings = body_postings
        self.vocabulary: list[str] = sorted(set(title_postings) | set(body_postings))

    @classmethod
    def from_result(cls, result: dict[str, Any]) -> 'SearchIndex':
        languages = {f['path']: f.get('language') or '' for f in result.get('files', [])}
        documents: list[Document] = []
        for file in result.get('files', []):
            documents.append(Document('file', file['path'], 0, file['path'].rsplit('/', 1)[-1], file.get('role', ''), file.get('language') or '', ''))
        for module in result.get('modules', []):
            for symbol in module.get('symbols', []):
                documents.append(Document('symbol', module['path'], symbol['line'], symbol['name'], symbol['kind'], module.get('language', ''), ''))
            for route in module.get('routes', []):
                title = f"{route['method']} {route.get('path') or ''}".strip()
                documents.append(Document('route', module['path'], route['line'], title, route.get('handler') or '', module.get('language', ''), 'route'))
        for evidence in result.get('source_evidence', []):
            documents.append(Document('evidence', evidence['path'], evidence['line'], evidence['title'], evidence['category'], languages.get(evidence['path'], ''), evidence['category']))
        return cls(documents)

    def _match_term(self, term: str) -> tuple[set[int], dict[int, int]]:
        """Documents matching one term. Score: name exact 4, name prefix 3,
        path/detail exact 2, path/detail prefix 1; a document keeps its best."""
        scores: dict[int, int] = {}

        def credit(postings: dict[str, list[int]], token: str, points: int) -> None:
            for doc_id in postings.get(token, ()):
                if scores.get(doc_id, 0) < points:
                    scores[doc_id] = points

        credit(self.title_postings, term, 4)
        credit(self.body_postings, term, 2)
        if len(term) >= 2:
            # Every token with this prefix sorts in [term, successor(term)).
            upper = term[:-1] + chr(ord(term[-1]) + 1)
            start = bisect.bisect_left(self.vocabulary, term)
            end = bisect.bisect_left(self.vocabulary, upper)
            for token in self.vocabulary[start:end]:
                if token != term:
                    credit(self.title_postings, token, 3)
                    credit(self.body_postings, token, 1)
        return set(scores), scores

    def search(self, query: str, limit: int = 100) -> dict[str, Any]:
        terms: list[str] = []
        filters: dict[str, str] = {}
        for raw in query.split():
            key, sep, value = raw.partition(':')
            if sep and key in ('kind', 'cat', 'lang', 'path') and value:
                filters[key] = value
            else:
                terms.extend(sorted(tokens(raw)) if not raw.isalnum() else [raw.lower()])
        if not terms and not filters:
            return {'query': query, 'total': 0, 'items': [], 'truncated': False}

        if terms:
            matches: set[int] | None = None
            score: dict[int, int] = {}
            # Intersect smallest first; the result can only shrink.
            per_term = sorted((self._match_term(term) for term in terms), key=lambda pair: len(pair[0]))
            for found, term_scores in per_term:
                matches = found if matches is None else matches & found
                if not matches:
                    break
                for doc_id in matches:
                    score[doc_id] = score.get(doc_id, 0) + term_scores[doc_id]
            candidates = matches or set()
        else:
            candidates = set(range(len(self.documents)))
            score = {}

        phrase = query.lower()
        results: list[tuple[int, int]] = []
        for doc_id in candidates:
            document = self.documents[doc_id]
            if 'kind' in filters and document.kind != filters['kind']:
                continue
            if 'cat' in filters and document.category != filters['cat']:
                continue
            if 'lang' in filters and document.language.lower() != filters['lang'].lower():
                continue
            if 'path' in filters and not document.path.startswith(filters['path']):
                continue
            bonus = 10 if document.title.lower() == phrase else 0
            results.append((-(score.get(doc_id, 0) + bonus), doc_id))
        results.sort()
        items = []
        for negative, doc_id in results[:limit]:
            document = self.documents[doc_id]
            items.append({
                'kind': document.kind, 'path': document.path, 'line': document.line or None,
                'title': document.title, 'detail': document.detail, 'category': document.category or None,
                'score': -negative,
            })
        return {'query': query, 'total': len(results), 'items': items, 'truncated': len(results) > limit}

    def linear_search(self, term: str) -> list[int]:
        """Substring scan used only as the benchmark baseline."""
        needle = term.lower()
        return [i for i, d in enumerate(self.documents) if needle in f'{d.title} {d.path} {d.detail}'.lower()]
