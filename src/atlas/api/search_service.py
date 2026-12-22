"""The API search service (ADR 014, ADR 015, ADR 016).

Three entry points, all thin wrappers over the engine and the query
layer - none of them reimplements retrieval:

- :func:`run_search` owns the whole search request path: enforce the
  configured limits (query length, page size, result window -
  violations are honest 422s, never silent truncation), serve the
  in-process cache's ranking when the index version is unchanged and
  re-render cards against the live store on every hit (ADR 016),
  adapt plain word runs with spelling correction and expansion while
  explicit boolean syntax goes to the parser untouched, compute
  candidates with the Phase 4 code path, intersect the metadata
  filters before any scoring (ADR 016), rank via
  ``search(candidates=...)``, and shape typed responses whose scores
  are the engine's, unchanged;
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
from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.analysis.analyzer import query_analyzer
from atlas.api.cache import SearchCache
from atlas.api.errors import (
    CODE_NOT_FOUND,
    CODE_VALIDATION_ERROR,
    ApiError,
)
from atlas.api.filters import DocumentFilters, apply_filters
from atlas.api.query_layer import QueryLayer
from atlas.api.rendering import result_item
from atlas.api.schemas import (
    AutocompleteItem,
    AutocompleteResponse,
    Correction,
    Expansion,
    QueryAnatomy,
    ResultItem,
    SearchRequest,
    SearchResponse,
    StageTiming,
    SuggestionResponse,
    SurfaceTokenResponse,
)
from atlas.api.semantic_runtime import reranker_for, semantic_runtime_for
from atlas.api.snippets import query_stems
from atlas.embeddings.store import MetadataFilter
from atlas.query.ast import AndQuery, NotQuery, OrQuery, PhraseQuery, Query
from atlas.query.parser import parse_query
from atlas.query.processing import (
    has_explicit_syntax,
    normalize_text,
    process_query,
    surface_tokens,
)
from atlas.retrieval.engine import SearchMethod, matched_documents, search
from atlas.retrieval.hybrid import hybrid_search

if TYPE_CHECKING:
    from atlas.analysis.analyzer import Analyzer
    from atlas.api.semantic_runtime import SemanticRuntime
    from atlas.api.services import Services
    from atlas.retrieval.engine import SearchResult

__all__ = [
    "RankingSnapshot",
    "complete",
    "doc_uuid_of",
    "query_layer_for",
    "run_search",
    "search_cache_for",
    "suggest",
]

# Upper bound on autocomplete requests; the trie walk is cheap, but an
# unbounded limit would make the response size (and latency) caller-driven.
_MAX_COMPLETIONS = 20


@dataclass(frozen=True, slots=True)
class RankingSnapshot:
    """What the cache holds: the engine's ranking, never rendered cards.

    ADR 016 amendment: the index version gates the *ranking* only.
    Metadata rows and cleaned body files can change without a
    re-index, so cards and snippets are rebuilt from the live store on
    every hit - a body file deleted since the miss yields a null
    snippet, exactly as A4 requires, even though the cache still holds
    the ranking. ``anatomy`` is safe to cache: it is derived from the
    query and the per-version query layer only.
    """

    total: int
    results: tuple[SearchResult, ...]
    stems: frozenset[str]
    anatomy: QueryAnatomy
    stages: tuple[StageTiming, ...] = ()
    """Measured pipeline stages (semantic modes; empty for lexical)."""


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


def search_cache_for(services: Services) -> SearchCache[RankingSnapshot]:
    """The live search cache, built from settings on first use (ADR 016).

    The cache itself enforces the only correctness rule there is: the
    index manifest version rides in every key, and a version change
    drops all entries.
    """
    cache: SearchCache[RankingSnapshot] | None = services.search_cache
    if cache is None:
        cache = SearchCache(services.settings.api.cache_max_entries)
        services.search_cache = cache
    return cache


def run_search(
    services: Services, request: SearchRequest, *, synthetic: bool = False
) -> SearchResponse:
    """Execute one search request end to end (see module docstring).

    ``synthetic`` marks the event as load-script traffic (never a real
    user); it changes nothing about the search itself.
    """
    api = services.settings.api
    _enforce_limits(request, api.max_query_length, api.max_page_size, api.max_result_window)

    # The visibility rule (ADR 024): background workers commit to the
    # same index directory from other processes; a long-lived API
    # process must pick up new manifest versions per request (a cheap
    # manifest read; a full reload only when something changed).
    services.index.reload_if_stale()

    started = time.perf_counter()
    request_id = _new_request_id()
    analyzer = query_analyzer()
    services.query_log.record(normalize_text(request.query))

    # ADR 016: the full request (query, method, page, filters, explain)
    # plus the index version is the key; a version change drops every
    # entry inside the cache, so a hit here is always same-version.
    cache = search_cache_for(services)
    # Phase 7: semantic rankings are versioned by the embedding version
    # as well as the index manifest - regenerating embeddings under a
    # new model invalidates cached semantic rankings (lexical keys are
    # unchanged, so Phase 6 cache behavior is byte-identical).
    semantic_mode = request.method in ("semantic", "hybrid", "hybrid_rerank")
    runtime = semantic_runtime_for(services) if semantic_mode else None
    version: int | str = (
        services.index.manifest_version
        if runtime is None
        else f"{services.index.manifest_version}@{runtime.context.version}"
    )
    cache_key = f"{version}:{request.model_dump_json()}"
    cached = cache.get(cache_key, version)
    if cached is not None:
        # The ranking is cached, the rendering is not: cards and
        # snippets are rebuilt from the live store on every hit, so a
        # body file deleted since the miss yields a null snippet (A4),
        # and took_ms measures this request's real work.
        return _finish(
            services,
            request,
            _render(services, request, cached, started),
            started,
            cache_hit=True,
            synthetic=synthetic,
            request_id=request_id,
        )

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
            snapshot = _empty_snapshot(request)
            cache.put(cache_key, version, snapshot)
            return _finish(
                services,
                request,
                _render(services, request, snapshot, started),
                started,
                cache_hit=False,
                synthetic=synthetic,
                request_id=request_id,
            )
        effective = processed.effective
        corrections = [
            Correction(original=c.original, corrected=c.corrected) for c in processed.corrections
        ]
        expansions = [
            Expansion(term=e.term, variants=list(e.variants)) for e in processed.expansions
        ]

    if request.method == "semantic":
        # The vector-only mode has no lexical leg: its total is the
        # aggregated document count (ADR 021), so the candidate
        # evaluation would be dead work. Parsing still happens below.
        candidates: tuple[uuid.UUID, ...] = ()
        total = 0
    else:
        candidates = matched_documents(services.index, effective, analyzer=analyzer)
        # ADR 016: metadata filters intersect the candidate set before any
        # scoring - `total` is the true post-filter total, and the ranking
        # runs over exactly the visible set, so filtering cannot distort it.
        candidates = apply_filters(services, candidates, _filters_of(request))
        total = len(candidates)

    # One parse serves the anatomy's phrases and the snippet highlighter;
    # a syntax error already surfaced as a 400 inside matched_documents.
    parsed = parse_query(effective)
    stems = query_stems(parsed, analyzer)

    if runtime is not None:
        semantic_response = _run_semantic(
            services,
            request,
            runtime,
            effective=effective,
            adapted=adapted,
            corrections=corrections,
            expansions=expansions,
            parsed=parsed,
            stems=stems,
            candidates=candidates,
            cache=cache,
            cache_key=cache_key,
            version=version,
            analyzer=analyzer,
            started=started,
        )
        return _finish(
            services,
            request,
            semantic_response,
            started,
            cache_hit=False,
            synthetic=synthetic,
            request_id=request_id,
        )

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

    snapshot = RankingSnapshot(
        total=total,
        results=tuple(page_results),
        stems=stems,
        anatomy=anatomy,
    )
    cache.put(cache_key, version, snapshot)
    return _finish(
        services,
        request,
        _render(services, request, snapshot, started),
        started,
        cache_hit=False,
        synthetic=synthetic,
        request_id=request_id,
    )


def _finish(
    services: Services,
    request: SearchRequest,
    response: SearchResponse,
    started: float,
    *,
    cache_hit: bool,
    synthetic: bool,
    request_id: str,
) -> SearchResponse:
    """Record the real search event, then return the response.

    Recording must never break search: failures are swallowed (and the
    event is simply lost - at-most-once analytics, stated in ADR 025).
    Query text is stored only under the privacy flag; otherwise only its
    salted hash leaves this function.
    """
    response = response.model_copy(update={"request_id": request_id})

    # Metrics always (cheap, in-process); event storage only when wired.
    from atlas.analytics.metrics import metrics

    registry = metrics()
    registry.histogram(
        "atlas_search_latency_ms", "Search request latency in milliseconds."
    ).observe((time.perf_counter() - started) * 1000.0, method=request.method)
    registry.counter("atlas_searches_total", "Search requests by method and cache outcome.").inc(
        method=request.method, cache_hit=str(cache_hit).lower()
    )

    event_store = services.event_store
    settings = services.settings.analytics
    if event_store is not None and settings.enabled:
        try:
            from atlas.analytics.events import SearchEvent, hash_query
            from atlas.api.analytics_support import analytics_salt

            event_store.record_search(
                SearchEvent(
                    request_id=request_id,
                    query_hash=hash_query(request.query, analytics_salt(services)),
                    query_text=request.query if settings.store_query_text else None,
                    method=request.method,
                    result_count=response.total,
                    latency_ms=(time.perf_counter() - started) * 1000.0,
                    cache_hit=cache_hit,
                    corrected=bool(response.query.corrections),
                    expanded=bool(response.query.expansions),
                    synthetic=synthetic,
                    filters={
                        name: str(value)
                        for name, value in (
                            ("domain", request.domain),
                            ("date_from", request.date_from),
                            ("date_to", request.date_to),
                            ("content_kind", request.content_kind),
                            ("language", request.language),
                        )
                        if value is not None
                    },
                )
            )
        except Exception:
            # Analytics must never break search: a lost event is acceptable,
            # a failed search is not (at-most-once analytics, ADR 025).
            import logging

            logging.getLogger("atlas.analytics").warning(
                "failed to record search event", exc_info=True
            )
    return response


def _run_semantic(
    services: Services,
    request: SearchRequest,
    runtime: SemanticRuntime,
    *,
    effective: str,
    adapted: bool,
    corrections: list[Correction],
    expansions: list[Expansion],
    parsed: Query,
    stems: frozenset[str],
    candidates: tuple[uuid.UUID, ...],
    cache: SearchCache[RankingSnapshot],
    cache_key: str,
    version: int | str,
    analyzer: Analyzer,
    started: float,
) -> SearchResponse:
    """Phase 7 path: lexical leg + vector leg + fusion (+ rerank).

    Filters bind both legs identically: the lexical leg scores the
    already-filtered candidate tuple; the vector leg carries the
    same dimensions as payload filters inside the store search.
    The embedder sees the user's raw query text (natural language
    embeds as written); the lexical leg sees the processed
    effective query, exactly as the lexical-only path does.
    """
    settings = services.settings
    semantic = settings.semantic
    filters = _filters_of(request)
    metadata_filter = MetadataFilter(
        domain=filters.domain,
        date_from=filters.date_from,
        date_to=filters.date_to,
        content_kind=filters.content_kind,
        language=filters.language,
    )
    reranker = reranker_for(services, runtime) if request.method == "hybrid_rerank" else None

    def document_text(doc_id: uuid.UUID) -> str:
        try:
            body, _headings = services.content.load_cleaned(doc_id)
        except (OSError, ValueError):
            return ""
        return body

    timings: dict[str, float] = {}
    window = request.page * request.page_size
    ranked_full = hybrid_search(
        services.index,
        raw_query=request.query,
        effective_query=effective,
        mode=request.method,
        context=runtime.context,
        k=window,
        fusion_config=semantic.fusion,
        lexical_candidates=candidates,
        metadata_filter=metadata_filter,
        score_threshold=semantic.score_threshold,
        lexical_depth=semantic.retrieval_depth_chunks,
        chunk_depth=semantic.retrieval_depth_chunks,
        reranker=reranker,
        rerank_top_n=semantic.rerank.top_n,
        document_text=document_text,
        explain=request.explain,
        timings_out=timings,
    )
    page_results = ranked_full[(request.page - 1) * request.page_size : window]

    meta = runtime.context.embedder.metadata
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
        embedding_model=meta.model_name,
        embedding_version=meta.version,
    )
    snapshot = RankingSnapshot(
        total=len(ranked_full),
        results=tuple(page_results),
        stems=stems,
        anatomy=anatomy,
        stages=tuple(
            StageTiming(name=name.removesuffix("_ms"), ms=round(ms, 3))
            for name, ms in timings.items()
        ),
    )
    cache.put(cache_key, version, snapshot)
    return _render(services, request, snapshot, started)


def _new_request_id() -> str:
    from atlas.analytics.events import new_request_id

    return new_request_id()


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


def _filters_of(request: SearchRequest) -> DocumentFilters:
    """The request's filter fields as one immutable filter object (ADR 016)."""
    return DocumentFilters(
        domain=request.domain,
        date_from=request.date_from,
        date_to=request.date_to,
        content_kind=request.content_kind,
        language=request.language,
    )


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


def _empty_snapshot(request: SearchRequest) -> RankingSnapshot:
    """Zero-result snapshot for queries with no analyzable terms."""
    return RankingSnapshot(
        total=0,
        results=(),
        stems=frozenset(),
        anatomy=QueryAnatomy(
            original=request.query,
            effective="",
            adapted=True,
            tokens=[],
            phrases=[],
            corrections=[],
            expansions=[],
        ),
    )


def _render(
    services: Services,
    request: SearchRequest,
    snapshot: RankingSnapshot,
    started: float,
) -> SearchResponse:
    """Shape a ranking snapshot into a response against the live store.

    Runs on the miss path (after caching) and on every hit: metadata
    and snippets always reflect the store as it is *now* (ADR 016
    amendment - the index version gates ranking, not content), and
    ``took_ms`` measures this request's real work, never a re-served
    measurement from the original miss.
    """
    analyzer = query_analyzer()
    items: list[ResultItem] = []
    for result in snapshot.results:
        item = result_item(services, result, snapshot.stems, analyzer)
        if item is not None:
            items.append(item)
    return SearchResponse(
        query=snapshot.anatomy,
        method=request.method,
        total=snapshot.total,
        page=request.page,
        page_size=request.page_size,
        took_ms=round((time.perf_counter() - started) * 1000.0, 3),
        results=items,
        # Stage timings describe the ranking computation that produced
        # the (possibly cached) snapshot; took_ms above is this
        # request's own measured work.
        stages=list(snapshot.stages),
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


def doc_uuid_of(doc_id: str) -> uuid.UUID:
    """Parse a result's ``doc_id`` back to a UUID (route helper)."""
    try:
        return uuid.UUID(doc_id)
    except ValueError as error:
        raise ApiError(404, CODE_NOT_FOUND, f"unknown document id: {doc_id}") from error
