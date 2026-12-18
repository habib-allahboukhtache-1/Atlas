"""Ranking signals as named, configurable features (ADR 011 § 2).

Four signals, each with its own weight in :class:`RankingConfig`:

- ``title_match``: ``W * (query terms present in the doc's title) /
  (query terms)`` - all query terms count equally (idf-weighted variants
  parked);
- ``phrase_bonus``: ``W`` per slop-0 phrase node the document matches
  exactly (the ADR 010 § 4 cost via the Boolean evaluator);
- ``url_match``: like ``title_match`` over the url field;
- ``freshness``: ``W * 0.5 ** (age_days / halflife_days)``; the caller
  injects ``timestamps`` (doc -> datetime) and ``now`` - the retrieval
  core never imports the ingestion store, and with no source provided
  freshness contributes nothing (its default weight is 0.0).

Only *fired* signals become components (a zero-value signal line would
add noise to explanations without changing any score).
"""

from __future__ import annotations

import datetime
from typing import TYPE_CHECKING

from atlas.query.ast import AndQuery, NotQuery, OrQuery, PhraseQuery, TermQuery
from atlas.ranking.explain import ScoreComponent
from atlas.retrieval.boolean import BooleanEvaluator

if TYPE_CHECKING:
    import uuid
    from collections.abc import Mapping

    from atlas.analysis.analyzer import Analyzer
    from atlas.indexing.index import Index
    from atlas.query.ast import Query
    from atlas.ranking.config import RankingConfig

__all__ = ["SignalComputer", "leaves"]


def leaves(node: Query) -> list[TermQuery | PhraseQuery]:
    """All term/phrase leaves of an AST, in traversal order.

    Public because the retrieval engine reuses the same leaf walk to
    build per-field scoring terms (one walk, one traversal order).
    """
    if isinstance(node, TermQuery | PhraseQuery):
        return [node]
    if isinstance(node, AndQuery | OrQuery):
        result: list[TermQuery | PhraseQuery] = []
        for operand in node.operands:
            result.extend(leaves(operand))
        return result
    if isinstance(node, NotQuery):
        return leaves(node.operand)
    raise TypeError(f"unknown query node: {node!r}")  # pragma: no cover


class SignalComputer:
    """Precomputes per-query signal inputs, then scores one doc at a time.

    Expensive parts (term -> document sets for title/url, exact-phrase
    match sets) are computed once per query; :meth:`compute` is O(fired
    signals) per document.
    """

    def __init__(
        self,
        index: Index,
        analyzer: Analyzer,
        query: Query,
        config: RankingConfig,
        timestamps: Mapping[uuid.UUID, datetime.datetime] | None = None,
        now: datetime.datetime | None = None,
    ) -> None:
        self._index = index
        self._config = config
        self._timestamps = timestamps
        self._now = now
        query_leaves = leaves(query)
        # Deduplicated analyzed query terms (stop-word-only terms drop out).
        terms: set[str] = set()
        for leaf in query_leaves:
            if isinstance(leaf, TermQuery):
                terms.update(token.text for token in analyzer.analyze(leaf.text))
        self._terms = sorted(terms)
        self._title_docs = self._field_doc_sets("title")
        self._url_docs = self._field_doc_sets("url")
        # Exact-phrase (slop 0) match sets, computed with the Boolean
        # evaluator's own phrase matcher (ADR 010 § 4).
        evaluator = BooleanEvaluator(index, analyzer)
        self._phrase_sets = [
            evaluator.phrase_docs(leaf)
            for leaf in query_leaves
            if isinstance(leaf, PhraseQuery) and leaf.slop == 0
        ]

    def _field_doc_sets(self, field: str) -> dict[str, frozenset[uuid.UUID]]:
        return {
            term: frozenset(posting.doc for posting in self._index.postings(field, term))
            for term in self._terms
        }

    def compute(self, doc: uuid.UUID) -> tuple[ScoreComponent, ...]:
        """Fired signal components for one document (empty when none fire)."""
        config = self._config
        components: list[ScoreComponent] = []
        if config.title_match > 0.0 and self._terms:
            hits = sum(1 for term in self._terms if doc in self._title_docs[term])
            if hits:
                components.append(
                    ScoreComponent(
                        name="title_match",
                        value=config.title_match * hits / len(self._terms),
                        detail=f"{hits}/{len(self._terms)} query terms in title",
                    )
                )
        if config.url_match > 0.0 and self._terms:
            hits = sum(1 for term in self._terms if doc in self._url_docs[term])
            if hits:
                components.append(
                    ScoreComponent(
                        name="url_match",
                        value=config.url_match * hits / len(self._terms),
                        detail=f"{hits}/{len(self._terms)} query terms in url",
                    )
                )
        if config.phrase_bonus > 0.0 and self._phrase_sets:
            count = sum(1 for matched in self._phrase_sets if doc in matched)
            if count:
                components.append(
                    ScoreComponent(
                        name="phrase_bonus",
                        value=config.phrase_bonus * count,
                        detail=f"{count} exact phrase(s) matched",
                    )
                )
        if config.freshness > 0.0 and self._timestamps is not None:
            stamp = self._timestamps.get(doc)
            if stamp is not None:
                now = self._now if self._now is not None else _utcnow()
                age_days = max(0.0, (now - stamp).total_seconds() / 86400.0)
                halflife = config.freshness_halflife_days
                components.append(
                    ScoreComponent(
                        name="freshness",
                        value=config.freshness * 0.5 ** (age_days / halflife),
                        detail=f"age {age_days:.2f} days, halflife {halflife:g} days",
                    )
                )
        return tuple(components)


def _utcnow() -> datetime.datetime:
    return datetime.datetime.now(datetime.UTC)
