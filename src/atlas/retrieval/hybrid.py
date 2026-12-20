"""The Phase 7 hybrid pipeline (ADR 019-021).

Query -> lexical (BM25 over the Phase 4 engine) + vector
(semantic) retrieval -> fusion (RRF or weighted) -> optional
cross-encoder rerank -> results. Every score in the returned
`SearchResult`s decomposes into explanation components that
`math.fsum` exactly to the displayed score:

- semantic: `semantic@best_chunk` = best-chunk cosine.
- hybrid (RRF): `rrf@lexical` + `rrf@semantic`, detail strings
  carrying the raw BM25 score / cosine and both ranks.
- hybrid_weighted: `weighted@lexical` + `weighted@semantic`.
- hybrid_rerank: `fusion@rrf` (pre-rerank fused score) +
  `rerank@cross_encoder` (delta to the cross-encoder score, with
  the measured latency of the rerank call in the detail).
  Documents beyond the rerank cut keep their fused score and a
  single `fusion@rrf` component.

The retrieval core still never reads the document store: bodies
arrive through the `document_text` callback (used to slice
rerank passages from semantic chunk offsets, or the body head
for lexical-only documents).
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING

from atlas.config import FusionConfig
from atlas.ranking.explain import Explanation, ScoreComponent
from atlas.ranking.rerank import RerankCandidate
from atlas.ranking.rerank import rerank_top_n as _rerank_top_n
from atlas.retrieval.engine import SearchMethod, SearchResult, search
from atlas.retrieval.fusion import reciprocal_rank_fusion, weighted_fusion_parts
from atlas.retrieval.semantic import SemanticDocResult, semantic_search

if TYPE_CHECKING:
    import uuid
    from collections.abc import Callable, Sequence

    from atlas.embeddings.store import MetadataFilter, VectorHit
    from atlas.indexing.index import Index
    from atlas.ranking.config import RankingConfig
    from atlas.ranking.rerank import Reranker
    from atlas.retrieval.semantic import SemanticContext

__all__ = ["HYBRID", "HYBRID_RERANK", "HYBRID_WEIGHTED", "SEMANTIC", "hybrid_search"]

SEMANTIC = "semantic"
HYBRID = "hybrid"
HYBRID_RERANK = "hybrid_rerank"
HYBRID_WEIGHTED = "hybrid_weighted"
_MODES = (SEMANTIC, HYBRID, HYBRID_RERANK, HYBRID_WEIGHTED)


def hybrid_search(
    index: Index,
    *,
    raw_query: str,
    effective_query: str,
    mode: str,
    context: SemanticContext,
    k: int,
    config: RankingConfig | None = None,
    fusion_config: FusionConfig | None = None,
    lexical_candidates: Sequence[uuid.UUID] | None = None,
    metadata_filter: MetadataFilter | None = None,
    score_threshold: float | None = None,
    lexical_depth: int = 100,
    chunk_depth: int = 100,
    reranker: Reranker | None = None,
    rerank_top_n: int = 20,
    document_text: Callable[[uuid.UUID], str] | None = None,
    explain: bool = True,
    timings_out: dict[str, float] | None = None,
) -> list[SearchResult]:
    """Run one Phase 7 mode; return the fused ranking, best first.

    ``raw_query`` feeds the embedder (natural text);
    ``effective_query`` feeds the lexical engine (adapted OR text).
    The full depth-bounded list is returned (``k`` is validated
    but does not truncate): callers slice pages/windows and use
    ``len(results)`` as the total.
    """
    if mode not in _MODES:
        raise ValueError(f"unknown hybrid mode {mode!r}; expected one of {_MODES}")
    if k <= 0:
        raise ValueError(f"k must be positive, got {k}")
    fusion = FusionConfig() if fusion_config is None else fusion_config

    started = time.perf_counter()
    semantic_results = semantic_search(
        context,
        raw_query,
        top_chunks=chunk_depth,
        filters=metadata_filter,
        score_threshold=score_threshold,
    )
    if timings_out is not None:
        timings_out["semantic_ms"] = (time.perf_counter() - started) * 1000.0
    semantic_rank = {r.doc: rank for rank, r in enumerate(semantic_results, start=1)}
    semantic_by_doc = {r.doc: r for r in semantic_results}

    if mode == SEMANTIC:
        return [
            SearchResult(
                doc=r.doc,
                score=r.score,
                explanation=Explanation.of(_semantic_components(r)) if explain else None,
                best_chunk=r.best,
                semantic_rank=semantic_rank[r.doc],
                semantic_score=r.score,
            )
            for r in semantic_results
        ]

    lex_started = time.perf_counter()
    lexical = search(
        index,
        effective_query,
        SearchMethod.BM25,
        k=lexical_depth,
        config=config,
        candidates=lexical_candidates,
        explain=explain,
    )
    if timings_out is not None:
        timings_out["lexical_ms"] = (time.perf_counter() - lex_started) * 1000.0
    fusion_started = time.perf_counter()
    lexical_rank = {r.doc: rank for rank, r in enumerate(lexical, start=1)}
    lexical_by_doc = {r.doc: r for r in lexical}

    traces: dict[uuid.UUID, _Trace] = {}
    if mode == HYBRID_WEIGHTED:
        parts = weighted_fusion_parts(
            [(r.doc, r.score) for r in lexical],
            [(r.doc, r.score) for r in semantic_results],
            lexical_weight=fusion.lexical_weight,
            semantic_weight=fusion.semantic_weight,
        )
        fused_pairs = sorted(
            ((doc, total) for doc, (_l, _s, total) in parts.items()),
            key=lambda item: (-item[1], item[0]),
        )
        for doc, (lex_part, sem_part, _total) in parts.items():
            traces[doc] = _Trace(lex_part=lex_part, sem_part=sem_part)
    else:
        fused_pairs = reciprocal_rank_fusion(
            [[r.doc for r in lexical], [r.doc for r in semantic_results]],
            k=fusion.rrf_k,
        )
        for doc, _score in fused_pairs:
            traces[doc] = _Trace(
                lex_part=(1.0 / (fusion.rrf_k + lexical_rank[doc]) if doc in lexical_rank else 0.0),
                sem_part=(
                    1.0 / (fusion.rrf_k + semantic_rank[doc]) if doc in semantic_rank else 0.0
                ),
            )

    if timings_out is not None:
        timings_out["fusion_ms"] = (time.perf_counter() - fusion_started) * 1000.0

    def components_for(doc: uuid.UUID) -> tuple[ScoreComponent, ...]:
        trace = traces[doc]
        lex_detail = _lex_detail(lexical_by_doc.get(doc), lexical_rank.get(doc))
        sem_detail = _sem_detail(semantic_by_doc.get(doc), semantic_rank.get(doc))
        if mode == HYBRID_WEIGHTED:
            return (
                ScoreComponent("weighted@lexical", trace.lex_part, lex_detail),
                ScoreComponent("weighted@semantic", trace.sem_part, sem_detail),
            )
        return (
            ScoreComponent("rrf@lexical", trace.lex_part, lex_detail),
            ScoreComponent("rrf@semantic", trace.sem_part, sem_detail),
        )

    def make_result(
        doc: uuid.UUID,
        score: float,
        components: tuple[ScoreComponent, ...],
        *,
        rerank_score: float | None = None,
    ) -> SearchResult:
        sem = semantic_by_doc.get(doc)
        lex = lexical_by_doc.get(doc)
        return SearchResult(
            doc=doc,
            score=score,
            explanation=Explanation.of(components) if explain else None,
            best_chunk=sem.best if sem is not None else None,
            lexical_rank=lexical_rank.get(doc),
            semantic_rank=semantic_rank.get(doc),
            semantic_score=sem.score if sem is not None else None,
            bm25_score=lex.score if lex is not None else None,
            fusion_score=dict(fused_pairs)[doc],
            rerank_score=rerank_score,
        )

    if mode != HYBRID_RERANK:
        return [make_result(doc, score, components_for(doc)) for doc, score in fused_pairs]

    # --- hybrid_rerank ---------------------------------------------------
    if reranker is None:
        raise ValueError("hybrid_rerank requires a reranker")
    if document_text is None:
        raise ValueError("hybrid_rerank requires document_text to build passages")

    candidates: list[RerankCandidate] = []
    for rank, (doc, fused_score) in enumerate(fused_pairs, start=1):
        sem = semantic_by_doc.get(doc)
        body = document_text(doc)
        text = body[sem.best.start : sem.best.end] if sem is not None else body[:800]
        candidates.append(
            RerankCandidate(doc=doc, text=text, prior_score=fused_score, prior_rank=rank)
        )

    rerank_started = time.perf_counter()
    reranked = _rerank_top_n(raw_query, candidates, reranker, rerank_top_n)
    latency_ms = (time.perf_counter() - rerank_started) * 1000.0
    if timings_out is not None:
        timings_out["rerank_ms"] = latency_ms

    results: list[SearchResult] = []
    for item in reranked:
        doc = item.doc
        components: tuple[ScoreComponent, ...]
        if item.rerank_score is None:
            components = (
                ScoreComponent(
                    "fusion@rrf",
                    item.prior_score,
                    f"beyond rerank top_n={rerank_top_n}; fused rank={item.prior_rank}",
                ),
            )
            results.append(make_result(doc, item.prior_score, components))
        else:
            delta = item.rerank_score - item.prior_score
            components = (
                ScoreComponent(
                    "fusion@rrf",
                    item.prior_score,
                    f"fused rank={item.prior_rank} "
                    f"lexical_rank={lexical_rank.get(doc)} "
                    f"semantic_rank={semantic_rank.get(doc)}",
                ),
                ScoreComponent(
                    "rerank@cross_encoder",
                    delta,
                    f"rerank_score={item.rerank_score:.4f} delta={delta:+.4f} "
                    f"latency_ms={latency_ms:.1f} model={reranker.model_name}",
                ),
            )
            results.append(
                make_result(doc, item.rerank_score, components, rerank_score=item.rerank_score)
            )
    return results


class _Trace:
    __slots__ = ("lex_part", "sem_part")

    def __init__(self, lex_part: float, sem_part: float) -> None:
        self.lex_part = lex_part
        self.sem_part = sem_part


def _semantic_components(result: SemanticDocResult) -> tuple[ScoreComponent, ...]:
    hit: VectorHit = result.best
    heading = f" heading={hit.heading!r}" if hit.heading else ""
    return (
        ScoreComponent(
            name="semantic@best_chunk",
            value=hit.score,
            detail=(
                f"cosine={hit.score:.6f} chunk={hit.chunk_index} "
                f"offsets={hit.start}:{hit.end}{heading}"
            ),
        ),
    )


def _lex_detail(lexical: SearchResult | None, rank: int | None) -> str:
    if lexical is None:
        return "not retrieved lexically"
    return f"bm25_score={lexical.score:.4f} rank={rank}"


def _sem_detail(semantic: SemanticDocResult | None, rank: int | None) -> str:
    if semantic is None:
        return "not retrieved semantically"
    return f"cosine={semantic.score:.6f} rank={rank} chunk={semantic.best.chunk_index}"
