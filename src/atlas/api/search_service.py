"""The API search service (ADR 014, ADR 015, ADR 016).

Three entry points, all thin wrappers over the engine and the query
layer - none of them reimplements retrieval:

- :func:`run_search` owns the whole search request path: enforce the
  configured limits (query length, page size, result window -
  violations are honest 422s, never silent truncation), adapt plain
  word runs with spelling correction and expansion while explicit
  boolean syntax goes to the parser untouched, compute candidates
  with the Phase 4 code path (A6 intersects filters here, before
  ranking), rank via ``search(candidates=...)``, and shape typed
  responses whose scores are the engine's, unchanged;
- :func:`suggest` runs the same correction pipeline without searching
  ("did you mean" before the user commits);
- :func:`complete` merges trie completions with popular past queries.

Every score returned by :func:`run_search` came out of
``atlas.retrieval.engine.search`` byte-for-byte; every number in a
response is measured, never estimated.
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
from atlas.api.query_layer import QueryLayer
from atlas.api.schemas import (
    AutocompleteItem,
    AutocompleteResponse,
    Correction,
    Expansion,
    HighlightRange,
    QueryAnatomy,
    ResultItem,
    ScoreComponentResponse,
    SearchRequest,
    SearchResponse,
    SnippetResponse,
    SuggestionResponse,
    SurfaceTokenResponse,
)
from atlas.api.snippets import build_snippet, query_stems
from atlas.query.ast import AndQuery, NotQuery, OrQuery, PhraseQuery, Query
from atlas.query.parser import parse_query
from atlas.query.processing import (
    has_explicit_syntax,
    normalize_text,
    process_query,
    surface_tokens,
)
from atlas.retrieval.engine import SearchMethod, SearchResult, matched_documents, search

if TYPE_CHECKING:
    from atlas.analysis.analyzer import Analyzer
    from atlas.api.services import Services

__all__ = [
    "complete",
    "doc_uuid_of",
    "query_layer_for",
    "run_search",
    "suggest",
]

# Upper bound on autocomplete requests; the trie walk is cheap, but an
# unbounded limit would make the response size (and latency) caller-driven.
_MAX_COMPLETIONS = 20


def query_layer_for(services: Services) -> QueryLayer:
    """The live query layer, rebuilt when the index version changes.

    ADR 015: vocabulary structures are cached per index manifest
    version - a steady index never pays the rebuild cost, and a stale
    structure can never serve a newer index.
    """
    layer = services.query_layer
    if layer is None or layer.index_version != services.index.manifest_version:
        layer = QueryLayer.for_index(services.index, services.settings.api)
        services.query_layer = layer
    return layer


def run_search(services: Services, request: SearchRequest) -> SearchResponse:
    """Execute one search request end to end (see module docstring)."""
    api = services.settings.api
    _enforce_limits(request, api.max_query_length, api.max_page_size, api.max_result_window)

    started = time.perf_counter()
    analyzer = query_analyzer()
    services.query_log.record(normalize_text(request.query))

    if has_explicit_syntax(request.query):
        # Deliberate syntax: parsed as-is; a syntax error surfaces as a
        # 400 invalid_query through the global handler, never a rewrite.
        # Spelling/expansion do not touch explicit queries (ADR 015
        # correction note): power users get exactly what they typed.
        effective = request.query
        adapted = False
        corrections: list[Correction] = []
        expansions: list[Expansion] = []
    else:
        layer = query_layer_for(services)
        processed = process_query(
            request.query,
            analyzer,
            spellchecker=layer.spellchecker,
            synonyms=layer.synonyms,
        )
        adapted = True
        if processed is None:
            # Stop-word-only or empty after analysis: honest zero result.
            return _empty_response(request, started)
        effective = processed.effective
        corrections = [
            Correction(original=c.original, corrected=c.corrected) for c in processed.corrections
        ]
        expansions = [
            Expansion(term=e.term, variants=list(e.variants)) for e in processed.expansions
        ]

    candidates = matched_documents(services.index, effective, analyzer=analyzer)
    # A6 (filters) intersects `candidates` here, before any scoring.
    total = len(candidates)

    # One parse serves the anatomy's phrases and the snippet highlighter;
    # a syntax error already surfaced as a 400 inside matched_documents.
    parsed = parse_query(effective)
    stems = query_stems(parsed, analyzer)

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
        item = _result_item(services, result, stems, analyzer)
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
        phrases=_phrases_of(parsed),
        corrections=corrections,
        expansions=expansions,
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


def suggest(services: Services, query: str) -> SuggestionResponse:
    """What ``query`` would be corrected to, without searching (ADR 015).

    Explicit-syntax queries never get suggestions - the caller typed
    deliberate syntax, so the honest answer is "nothing to suggest".
    """
    api = services.settings.api
    if len(query) > api.max_query_length:
        raise ApiError(
            422, CODE_VALIDATION_ERROR, f"query exceeds {api.max_query_length} characters"
        )

    started = time.perf_counter()
    suggestions: list[Correction] = []
    if not has_explicit_syntax(query):
        layer = query_layer_for(services)
        processed = process_query(
            query,
            query_analyzer(),
            spellchecker=layer.spellchecker,
            synonyms=layer.synonyms,
        )
        if processed is not None:
            suggestions = [
                Correction(original=c.original, corrected=c.corrected)
                for c in processed.corrections
            ]
    return SuggestionResponse(
        query=query,
        suggestions=suggestions,
        took_ms=round((time.perf_counter() - started) * 1000.0, 3),
    )


def complete(services: Services, prefix: str, limit: int) -> AutocompleteResponse:
    """Prefix completions: vocabulary trie merged with popular queries.

    Both sources are ranked by their own weight (document frequency /
    search count) and merged deterministically by ``(-weight, text)``.
    The prefix is lowercased for matching; the trie stores index terms.
    """
    started = time.perf_counter()
    api = services.settings.api
    bounded = max(1, min(limit, _MAX_COMPLETIONS))
    needle = prefix.lower()

    items: list[AutocompleteItem] = []
    layer = query_layer_for(services)
    if api.autocomplete_enabled and layer.trie is not None:
        for text, document_frequency in layer.trie.complete(needle, bounded):
            items.append(
                AutocompleteItem(text=text, source="vocabulary", weight=document_frequency)
            )
    for text, count in services.query_log.popular(needle, bounded):
        items.append(AutocompleteItem(text=text, source="queries", weight=count))

    items.sort(key=lambda item: (-item.weight, item.text))
    return AutocompleteResponse(
        items=items[:bounded],
        took_ms=round((time.perf_counter() - started) * 1000.0, 3),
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


def _result_item(
    services: Services,
    result: SearchResult,
    stems: frozenset[str],
    analyzer: Analyzer,
) -> ResultItem | None:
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
        snippet=_snippet_for(services, result.doc, stems, analyzer),
        explanation=explanation,
    )


def _snippet_for(
    services: Services,
    doc_id: uuid.UUID,
    stems: frozenset[str],
    analyzer: Analyzer,
) -> SnippetResponse | None:
    """Build one result snippet; None when the cleaned body is unavailable.

    The index row exists but the content file does not (or is corrupt):
    the card still renders from metadata, and the snippet is honestly
    null - never a fabricated passage, never a 500.
    """
    try:
        body, _headings = services.content.load_cleaned(doc_id)
    except (OSError, ValueError):
        return None
    snippet = build_snippet(
        body,
        stems,
        analyzer,
        max_chars=services.settings.api.snippet_max_chars,
    )
    return SnippetResponse(
        text=snippet.text,
        highlights=[
            HighlightRange(start=highlight.start, end=highlight.end)
            for highlight in snippet.highlights
        ],
        truncated_start=snippet.truncated_start,
        truncated_end=snippet.truncated_end,
    )


def doc_uuid_of(doc_id: str) -> uuid.UUID:
    """Parse a result's ``doc_id`` back to a UUID (route helper)."""
    try:
        return uuid.UUID(doc_id)
    except ValueError as error:
        raise ApiError(404, CODE_NOT_FOUND, f"unknown document id: {doc_id}") from error
