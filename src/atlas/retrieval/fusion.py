"""Hybrid fusion of ranked lists (Phase 7, ADR 021).

Two combiners over per-retriever ranked lists of document UUIDs:

- **Reciprocal Rank Fusion** (primary): `score(d) = sum over
  retrievers of 1 / (k + rank_r(d))`, absent retrievers contribute
  0. Scale-free - BM25's unbounded scores and cosine's bounded
  scores meet as ranks. k configurable (default 60).
- **Weighted score fusion** (comparison): each list's scores are
  min-max normalized to [0, 1] (a constant list normalizes its
  members to 1.0), combined with typed-config weights; absent
  retrievers contribute 0.

Both sort by `(score desc, doc UUID asc)` - the lexical engine's
determinism discipline (ADR 011). Formulas and a hand-computed
worked example: `docs/algorithms/fusion.md`.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

__all__ = ["reciprocal_rank_fusion", "weighted_fusion", "weighted_fusion_parts"]


def reciprocal_rank_fusion(
    rankings: Sequence[Sequence[uuid.UUID]],
    *,
    k: int = 60,
) -> list[tuple[uuid.UUID, float]]:
    """Fuse ranked lists by RRF; returns [(doc, score)] best-first."""
    if k < 0:
        raise ValueError(f"rrf k must be >= 0, got {k}")
    scores: dict[uuid.UUID, float] = {}
    for ranking in rankings:
        seen: set[uuid.UUID] = set()
        for position, doc in enumerate(ranking):
            if doc in seen:  # a duplicated doc in one list counts once (best rank)
                continue
            seen.add(doc)
            scores[doc] = scores.get(doc, 0.0) + 1.0 / (k + position + 1)
    return sorted(scores.items(), key=lambda item: (-item[1], item[0]))


def _normalize(scores: dict[uuid.UUID, float]) -> dict[uuid.UUID, float]:
    if not scores:
        return {}
    low = min(scores.values())
    high = max(scores.values())
    if high == low:
        return {doc: 1.0 for doc in scores}
    span = high - low
    return {doc: (score - low) / span for doc, score in scores.items()}


def weighted_fusion_parts(
    lexical: Sequence[tuple[uuid.UUID, float]],
    semantic: Sequence[tuple[uuid.UUID, float]],
    *,
    lexical_weight: float = 0.5,
    semantic_weight: float = 0.5,
) -> dict[uuid.UUID, tuple[float, float, float]]:
    """Per-document `(lexical_part, semantic_part, total)` for weighted fusion.

    The parts are the explain decomposition (ADR 021): each part
    is weight x that retriever's min-max-normalized score (0 when
    absent), and the parts fsum exactly to the fused total.
    """
    if lexical_weight < 0 or semantic_weight < 0:
        raise ValueError("fusion weights must be >= 0")
    if lexical_weight == 0 and semantic_weight == 0:
        raise ValueError("at least one fusion weight must be positive")

    def best_scores(pairs: Sequence[tuple[uuid.UUID, float]]) -> dict[uuid.UUID, float]:
        best: dict[uuid.UUID, float] = {}
        for doc, score in pairs:
            if doc not in best or score > best[doc]:
                best[doc] = score
        return best

    lex_norm = _normalize(best_scores(lexical))
    sem_norm = _normalize(best_scores(semantic))
    parts: dict[uuid.UUID, tuple[float, float, float]] = {}
    for doc in set(lex_norm) | set(sem_norm):
        lex_part = lexical_weight * lex_norm.get(doc, 0.0)
        sem_part = semantic_weight * sem_norm.get(doc, 0.0)
        parts[doc] = (lex_part, sem_part, lex_part + sem_part)
    return parts


def weighted_fusion(
    lexical: Sequence[tuple[uuid.UUID, float]],
    semantic: Sequence[tuple[uuid.UUID, float]],
    *,
    lexical_weight: float = 0.5,
    semantic_weight: float = 0.5,
) -> list[tuple[uuid.UUID, float]]:
    """Fuse two scored lists by min-max-normalized weighted sum."""
    parts = weighted_fusion_parts(
        lexical, semantic, lexical_weight=lexical_weight, semantic_weight=semantic_weight
    )
    return sorted(
        ((doc, total) for doc, (_lex, _sem, total) in parts.items()),
        key=lambda item: (-item[1], item[0]),
    )
