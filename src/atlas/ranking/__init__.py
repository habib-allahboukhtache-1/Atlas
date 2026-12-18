"""Phase 4 ranking: TF-IDF, BM25 and BM25F over the Atlas index (ADR 010).

Every method consumes analyzed query terms (:class:`ScoringTerm`) and the
index read API, and returns :class:`DocumentScore` objects whose
contributions sum exactly to the score (the explain contract, ADR 011).
"""

from __future__ import annotations

from atlas.ranking.bm25 import BM25Config, BM25Ranker, bm25_component
from atlas.ranking.bm25f import BM25FConfig, BM25FRanker, FieldWeights
from atlas.ranking.config import RankingConfig
from atlas.ranking.explain import Explanation, ScoreComponent
from atlas.ranking.scoring import (
    DocumentScore,
    PostingCache,
    ScoringTerm,
    TermContribution,
    expand_fields,
)
from atlas.ranking.tfidf import TfIdfRanker

__all__ = [
    "BM25Config",
    "BM25FConfig",
    "BM25FRanker",
    "BM25Ranker",
    "DocumentScore",
    "Explanation",
    "FieldWeights",
    "PostingCache",
    "RankingConfig",
    "ScoreComponent",
    "ScoringTerm",
    "TermContribution",
    "TfIdfRanker",
    "bm25_component",
    "expand_fields",
]
