"""The Phase 4 retrieval surface (ADR 011 sections 1-4).

One entry point, :func:`search`, for Phases 5 and 6:

- ``method`` selects boolean (no scoring: matches in doc-UUID order,
  ``score = 0.0``) or a scored method (``tfidf``, ``bm25``, ``bm25f``);
- scored methods take candidates = documents matching the **whole AST**
  under Boolean semantics (the same evaluator the boolean method uses),
  score every candidate, and rank by ``(score desc, doc UUID asc)`` -
  the UUID tie-break makes results deterministic under float ties;
- ranking signals (ADR 011 section 2) add named contributions on top of
  the base score; their weights live in the typed :class:`RankingConfig`;
- ``explain=True`` attaches an :class:`Explanation` whose component
  values ``math.fsum`` **exactly** to the result score (ADR 011
  section 3) - and the score itself *is* that fsum, with or without an
  attached explanation;
- top-K is heap-based over the total-order key (ADR 011 section 4): the
  (score desc, UUID asc) order is ``heapq.nsmallest`` over
  ``(-score, doc)``, identical to a full sort's first k (tested). The
  ADR's ``nlargest`` wording is arithmetically impossible on
  ``(-score, doc)``; a correction note records the fix.

Query terms go through the same analyzer as indexing (``query_analyzer()``
by default, which *is* ``index_analyzer()``). Unqualified AST leaves
carry the parser's default field (``body``), so both matching and scoring
use that field; ``field:term`` leaves use their own field.
"""

from __future__ import annotations

import heapq
from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from atlas.analysis.analyzer import query_analyzer
from atlas.query.parser import parse_query
from atlas.ranking.bm25 import BM25Config, BM25Ranker
from atlas.ranking.bm25f import BM25FConfig, BM25FRanker, FieldWeights
from atlas.ranking.config import RankingConfig
from atlas.ranking.explain import Explanation, ScoreComponent
from atlas.ranking.scoring import ScoringTerm, TermContribution
from atlas.ranking.signals import SignalComputer, leaves
from atlas.ranking.tfidf import TfIdfRanker
from atlas.retrieval.boolean import BooleanEvaluator

if TYPE_CHECKING:
    import datetime
    import uuid
    from collections.abc import Mapping, Sequence

    from atlas.analysis.analyzer import Analyzer
    from atlas.embeddings.store import VectorHit
    from atlas.indexing.index import Index
    from atlas.query.ast import Query

__all__ = ["SearchMethod", "SearchResult", "matched_documents", "search", "top_k"]


class SearchMethod(Enum):
    """The four retrieval methods (ADR 011 section 1)."""

    BOOLEAN = "boolean"
    TFIDF = "tfidf"
    BM25 = "bm25"
    BM25F = "bm25f"


@dataclass(frozen=True, slots=True)
class SearchResult:
    """One ranked result: document, total score, optional explanation.

    Phase 7 fields are additive and default to ``None``: lexical
    results leave them unset; semantic/hybrid results populate the
    best chunk, per-retriever ranks/scores and fusion/rerank
    traces the X-ray renders. ``score`` remains the fsum of the
    explanation components in every mode (ADR 021).
    """

    doc: uuid.UUID
    score: float
    explanation: Explanation | None
    best_chunk: VectorHit | None = None
    lexical_rank: int | None = None
    semantic_rank: int | None = None
    semantic_score: float | None = None
    bm25_score: float | None = None
    fusion_score: float | None = None
    rerank_score: float | None = None


def matched_documents(
    index: Index,
    query: str,
    *,
    analyzer: Analyzer | None = None,
) -> tuple[uuid.UUID, ...]:
    """The full candidate tuple for ``query``: parse + Boolean evaluation.

    The exact code path :func:`search` uses internally (ADR 016), exposed
    so callers can intersect candidates with metadata filters *before*
    ranking without evaluating twice.
    """
    resolved_analyzer = query_analyzer() if analyzer is None else analyzer
    ast = parse_query(query)
    return BooleanEvaluator(index, resolved_analyzer).evaluate(ast)


def search(
    index: Index,
    query: str,
    method: SearchMethod | str,
    *,
    k: int = 10,
    config: RankingConfig | None = None,
    analyzer: Analyzer | None = None,
    timestamps: Mapping[uuid.UUID, datetime.datetime] | None = None,
    now: datetime.datetime | None = None,
    explain: bool = False,
    candidates: Sequence[uuid.UUID] | None = None,
) -> list[SearchResult]:
    """Run ``query`` against ``index`` and return up to ``k`` results.

    Raises ``QuerySyntaxError`` for malformed queries and ``ValueError``
    for ``k <= 0``. The retrieval core never imports the ingestion
    store: freshness arrives only through ``timestamps``/``now``.

    ``candidates`` (ADR 016) overrides the candidate set: when given,
    the Boolean evaluation step is skipped and scoring runs over exactly
    these documents - filters applied before ranking cannot distort the
    ranking. ``None`` (default) keeps the Phase 4 behavior byte-for-byte.
    """
    if k <= 0:
        raise ValueError(f"k must be positive, got {k}")
    resolved = RankingConfig() if config is None else config
    resolved_analyzer = query_analyzer() if analyzer is None else analyzer
    method_name = SearchMethod(method).value
    ast = parse_query(query)
    if candidates is None:
        candidates = BooleanEvaluator(index, resolved_analyzer).evaluate(ast)
    else:
        candidates = tuple(candidates)

    if method_name == SearchMethod.BOOLEAN.value:
        # No scoring: matched documents in doc-UUID order, score 0.0.
        return [
            SearchResult(doc, 0.0, Explanation(()) if explain else None) for doc in candidates[:k]
        ]

    base = _base_scores(
        index,
        method_name,
        candidates,
        _scoring_terms(ast, resolved_analyzer),
        resolved,
    )
    signals = SignalComputer(index, resolved_analyzer, ast, resolved, timestamps, now)

    results: list[SearchResult] = []
    for doc, components in base:
        components = components + signals.compute(doc)
        explanation = Explanation.of(components)
        # The score IS the fsum of the components (ADR 011 section 3),
        # with or without an attached explanation.
        results.append(SearchResult(doc, explanation.total, explanation if explain else None))
    return top_k(results, k)


def top_k(results: Sequence[SearchResult], k: int) -> list[SearchResult]:
    """Heap top-K under (score desc, doc UUID asc) (ADR 011 section 4).

    ``heapq.nsmallest`` over ``(-score, doc)``: the smallest ``-score``
    is the largest score, and UUID ties break ascending. Identical to a
    full sort's first k (tested); ``k >= len(results)`` returns
    everything, ``k <= 0`` raises.
    """
    if k <= 0:
        raise ValueError(f"k must be positive, got {k}")
    return heapq.nsmallest(k, results, key=lambda result: (-result.score, result.doc))


# --- internals ---------------------------------------------------------------------


def _base_scores(
    index: Index,
    method_name: str,
    candidates: tuple[uuid.UUID, ...],
    scoring_terms: Sequence[ScoringTerm],
    config: RankingConfig,
) -> list[tuple[uuid.UUID, tuple[ScoreComponent, ...]]]:
    """Per-candidate term contributions from the chosen scored method."""
    if method_name == SearchMethod.TFIDF.value:
        scored = TfIdfRanker(index, cosine=config.cosine).score_all(candidates, scoring_terms)
    elif method_name == SearchMethod.BM25.value:
        scored = BM25Ranker(index, BM25Config(k1=config.k1, b=config.b)).score_all(
            candidates, scoring_terms
        )
    elif method_name == SearchMethod.BM25F.value:
        weights = config.field_weights or FieldWeights()
        scored = BM25FRanker(
            index, BM25FConfig(k1=config.k1, b=config.b, weights=weights)
        ).score_all(candidates, scoring_terms)
    else:  # pragma: no cover - SearchMethod gates the branches above
        raise ValueError(f"unknown method {method_name!r}")
    return [(score.doc, _components(score.contributions)) for score in scored]


def _components(contributions: Sequence[TermContribution]) -> tuple[ScoreComponent, ...]:
    """Explain-style components for one document's term contributions."""
    return tuple(
        ScoreComponent(
            name=f"{contribution.term}@{contribution.field}",
            value=contribution.score,
            detail=(f"tf={contribution.tf} df={contribution.df} weight={contribution.weight:g}"),
        )
        for contribution in contributions
    )


def _scoring_terms(ast: Query, analyzer: Analyzer) -> list[ScoringTerm]:
    """Analyzed query terms for scoring, in AST order.

    Term leaves contribute one ``ScoringTerm`` per analyzed token; phrase
    leaves contribute their constituent tokens too (v1: phrases score as
    their terms - proximity is handled by matching, not scoring; proper
    phrase scoring is parked). Duplicate terms keep occurrences so the
    cosine option sees query-side tf.
    """
    terms: list[ScoringTerm] = []
    for leaf in leaves(ast):
        for token in analyzer.analyze(leaf.text):
            terms.append(ScoringTerm(field=leaf.field, text=token.text))
    return terms
