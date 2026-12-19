"""The document endpoints' service (task A5).

Two entry points, both thin over the store, the content store and the
engine - no retrieval or storage logic lives here:

- :func:`get_document` returns the real metadata row plus the cleaned
  body from disk. A missing content file is an honest ``body: null``
  (the metadata is real; the content is not fabricated); a missing
  metadata row is a 404.
- :func:`find_similar` is the *lexical* similar-documents endpoint:
  the document's own most frequent index terms - read from the
  analyzed token sidecar the ingestion pipeline wrote, falling back to
  re-analyzing the cleaned body - become an OR-joined BM25 query over
  the whole index, and the source document is excluded from the
  results. No embeddings anywhere near this endpoint in Phase 6; the
  response carries ``lexical: true`` so the UI can never imply
  semantic similarity.
"""

from __future__ import annotations

import contextlib
import time
from typing import TYPE_CHECKING

from atlas.analysis.analyzer import query_analyzer
from atlas.api.errors import CODE_NOT_FOUND, ApiError
from atlas.api.rendering import result_item
from atlas.api.schemas import DocumentResponse, ResultItem, SimilarResponse
from atlas.api.search_service import doc_uuid_of
from atlas.retrieval.engine import SearchMethod, search

if TYPE_CHECKING:
    import uuid

    from atlas.analysis.analyzer import Analyzer
    from atlas.api.services import Services

__all__ = ["find_similar", "get_document"]


def get_document(services: Services, doc_id: str) -> DocumentResponse:
    """One document: real metadata row + cleaned content from disk."""
    uid = doc_uuid_of(doc_id)
    doc = services.store.get(uid)
    if doc is None:
        raise ApiError(404, CODE_NOT_FOUND, f"unknown document id: {doc_id}")
    try:
        body, headings = services.content.load_cleaned(uid)
    except (OSError, ValueError):
        # The row exists but the content file does not (or is corrupt):
        # the metadata is real, the content is honestly null.
        body, headings = None, []
    return DocumentResponse(
        id=str(uid),
        canonical_source=doc.canonical_source,
        title=doc.title,
        description=doc.description,
        body=body,
        headings=headings,
        language=doc.language,
        published_at=doc.published_at,
        author=doc.author,
        source_system=doc.source_system,
        content_kind=doc.content_kind.value,
        content_hash=doc.content_hash,
        extraction_status=doc.extraction_status.value,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def find_similar(services: Services, doc_id: str, limit: int) -> SimilarResponse:
    """Lexical look-alikes: the document's top terms as a BM25 query."""
    uid = doc_uuid_of(doc_id)
    if services.store.get(uid) is None:
        raise ApiError(404, CODE_NOT_FOUND, f"unknown document id: {doc_id}")

    started = time.perf_counter()
    analyzer = query_analyzer()
    terms = _top_terms(services, uid, analyzer)
    if not terms:
        # No analyzable content at all: the row exists, so this is an
        # honest empty list - never an error, never a fabricated query.
        return SimilarResponse(
            lexical=True,
            terms=[],
            query="",
            took_ms=round((time.perf_counter() - started) * 1000.0, 3),
            results=[],
        )

    # Bare index terms, OR-joined: the parser's tokenizer keeps internal
    # hyphens/apostrophes inside one word (TOKEN_RE, ADR 007), and the
    # engine re-analyzes each term through the same analyzer path the
    # search endpoint uses - stems re-resolve stably (A4).
    query = " OR ".join(terms)
    # k = limit + 1: the source document is excluded after ranking, so
    # one extra slot keeps a full page when it lands inside the window.
    ranked = search(services.index, query, SearchMethod.BM25, k=limit + 1, analyzer=analyzer)

    stems = frozenset(terms)
    items: list[ResultItem] = []
    for result in ranked:
        if result.doc == uid:
            continue
        item = result_item(services, result, stems, analyzer)
        if item is not None:
            items.append(item)
        if len(items) >= limit:
            break

    return SimilarResponse(
        lexical=True,
        terms=terms,
        query=query,
        took_ms=round((time.perf_counter() - started) * 1000.0, 3),
        results=items,
    )


# --- internals ---------------------------------------------------------------------


def _top_terms(services: Services, doc_id: uuid.UUID, analyzer: Analyzer) -> list[str]:
    """The document's most frequent index terms, in deterministic order.

    Primary source: the token sidecar the ingestion pipeline wrote -
    the exact stream the index holds. Fallback: re-analyze the cleaned
    body with the same analyzer bundle (the pipeline analyzed exactly
    that text). Missing or corrupt content yields no terms, which the
    caller turns into an honest empty similar-list. Ranking is
    ``(-frequency, term)``, so ties break deterministically.
    """
    texts: list[str] | None = None
    with contextlib.suppress(OSError, ValueError):
        texts = [token.text for token in services.content.load_tokens(doc_id)]
    if texts is None:
        try:
            body, _headings = services.content.load_cleaned(doc_id)
        except (OSError, ValueError):
            return []
        texts = [token.text for token in analyzer.analyze(body)]

    counts: dict[str, int] = {}
    for text in texts:
        counts[text] = counts.get(text, 0) + 1
    ranked = sorted(counts.items(), key=lambda item: (-item[1], item[0]))
    return [text for text, _count in ranked[: services.settings.api.similar_max_terms]]
