"""The API search service (ADR 014, ADR 015, ADR 016).

One function, :func:`run_search`, owns the whole request path:

1. enforce the configured limits (query length, page size, result
   window) - violations are honest 422s, never silent truncation;
2. adapt plain word runs to forgiving OR queries (ADR 013 rules) while
   explicit boolean syntax goes to the parser untouched;
3. compute candidates with the Phase 4 code path, apply metadata
   filters (A6 adds them here, before ranking, ADR 016);
4. rank over exactly the candidate set via ``search(candidates=...)``;
5. shape typed responses - scores are the engine's, numbers are
   measured, anatomy is complete.

The service never reimplements retrieval: every score it returns came
out of ``atlas.retrieval.engine.search`` unchanged.
"""

from __future__ import annotations

import time
import uuid
from typing import TYPE_CHECKING

from atlas.analysis.analyzer import query_analyzer
from atlas.api.errors import (
    CODE_NOT_FOUND,
    CODE_VALIDATION_ERROR,
    ApiError,
)
from atlas.api.schemas import (
    QueryAnatomy,
    ResultItem,
    ScoreComponentResponse,
    SearchRequest,
    SearchResponse,
    SurfaceTokenResponse,
)
from atlas.query.ast import AndQuery, NotQuery, OrQuery, PhraseQuery, Query
from atlas.query.parser import parse_query
from atlas.query.processing import (
    adapt_natural_language,
    has_explicit_syntax,
    surface_tokens,
)
from atlas.retrieval.engine import SearchMethod, SearchResult, matched_documents, search

if TYPE_CHECKING:
    from atlas.api.services import Services

__all__ = ["doc_uuid_of", "run_search"]


def run_search(services: Services, request: SearchRequest) -> SearchResponse:
    """Execute one search request end to end (see module docstring)."""
    api = services.settings.api
    _enforce_limits(request, api.max_query_length, api.max_page_size, api.max_result_window)

    started = time.perf_counter()
    analyzer = query_analyzer()

    if has_explicit_syntax(request.query):
        # Deliberate syntax: parsed as-is; a syntax error surfaces as a
        # 400 invalid_query through the global handler, never a rewrite.
        effective = request.query
        adapted = False
    else:
        adapted_query = adapt_natural_language(request.query, analyzer)
        if adapted_query is None:
            # Stop-word-only or empty after analysis: honest zero result.
            return _empty_response(request, started)
        effective = adapted_query
        adapted = True

    candidates = matched_documents(services.index, effective, analyzer=analyzer)
    # A6 (filters) intersects `candidates` here, before any scoring.
    total = len(candidates)

    window = request.page * request.page_size
    ranked = search(
        services.index,
        effective,
        SearchMethod(request.method),
        k=window,
        candidates=candidates,
        explain=request.explain,
    )
    page_results = ranked[(request.page - 1) * request.page_size : window]

    items: list[ResultItem] = []
    for result in page_results:
        item = _result_item(services, result)
        if item is not None:
            items.append(item)

    anatomy = QueryAnatomy(
        original=request.query,
        effective=effective,
        adapted=adapted,
        tokens=[
            SurfaceTokenResponse(word=token.word, stem=token.stem, position=token.position)
            for token in surface_tokens(effective, analyzer)
        ],
        phrases=_phrases_of(parse_query(effective)),
        corrections=[],  # A3: BK-tree spelling correction fills these
        expansions=[],  # A3: synonyms fill these
    )

    return SearchResponse(
        query=anatomy,
        method=request.method,
        total=total,
        page=request.page,
        page_size=request.page_size,
        took_ms=round((time.perf_counter() - started) * 1000.0, 3),
        results=items,
    )


# --- internals ---------------------------------------------------------------------


def _enforce_limits(
    request: SearchRequest, max_length: int, max_page_size: int, max_window: int
) -> None:
    if len(request.query) > max_length:
        raise ApiError(422, CODE_VALIDATION_ERROR, f"query exceeds {max_length} characters")
    if request.page_size > max_page_size:
        raise ApiError(422, CODE_VALIDATION_ERROR, f"page_size exceeds {max_page_size}")
    if request.page * request.page_size > max_window:
        raise ApiError(
            422,
            CODE_VALIDATION_ERROR,
            f"page * page_size exceeds the result window ({max_window})",
        )


def _empty_response(request: SearchRequest, started: float) -> SearchResponse:
    """Zero-result response for queries with no analyzable terms."""
    return SearchResponse(
        query=QueryAnatomy(
            original=request.query,
            effective="",
            adapted=True,
            tokens=[],
            phrases=[],
            corrections=[],
            expansions=[],
        ),
        method=request.method,
        total=0,
        page=request.page,
        page_size=request.page_size,
        took_ms=round((time.perf_counter() - started) * 1000.0, 3),
        results=[],
    )


def _phrases_of(node: Query) -> list[str]:
    """Phrase texts in the AST, in tree order (query anatomy)."""
    if isinstance(node, PhraseQuery):
        return [node.text]
    if isinstance(node, NotQuery):
        return _phrases_of(node.operand)
    if isinstance(node, AndQuery | OrQuery):
        found: list[str] = []
        for operand in node.operands:
            found.extend(_phrases_of(operand))
        return found
    return []


def _result_item(services: Services, result: SearchResult) -> ResultItem | None:
    """Shape one engine result; None when the store has no metadata row.

    The index is built from the store, so a missing row means the two
    disagree - the honest response drops the unrenderable card rather
    than inventing metadata.
    """
    doc = services.store.get(result.doc)
    if doc is None:
        return None
    explanation = None
    if result.explanation is not None:
        explanation = [
            ScoreComponentResponse(
                name=component.name, value=component.value, detail=component.detail
            )
            for component in result.explanation.components
        ]
    return ResultItem(
        doc_id=str(result.doc),
        score=result.score,
        title=doc.title,
        source=doc.canonical_source,
        published_at=doc.published_at,
        content_kind=doc.content_kind.value,
        language=doc.language,
        explanation=explanation,
    )


def doc_uuid_of(doc_id: str) -> uuid.UUID:
    """Parse a result's ``doc_id`` back to a UUID (route helper)."""
    try:
        return uuid.UUID(doc_id)
    except ValueError as error:
        raise ApiError(404, CODE_NOT_FOUND, f"unknown document id: {doc_id}") from error
