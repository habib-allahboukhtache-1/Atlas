"""Typed ranking configuration (ADR 011 § 2).

One frozen dataclass carries every tunable of the retrieval surface:
the signal weights, the freshness halflife, and the scored-method
parameters (TF-IDF cosine switch, BM25 ``k1``/``b``, BM25F field
weights). ``SearchParams`` overrides are ``None``-fields that fall back
to this config; validation happens in ``__post_init__`` in the same
style as ``MergePolicy`` (ADR 009).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atlas.ranking.bm25f import FieldWeights

__all__ = ["RankingConfig"]


@dataclass(frozen=True, slots=True)
class RankingConfig:
    """Every Phase 4 ranking weight and parameter, validated.

    Signal defaults (ADR 011 § 2): title_match 0.5, phrase_bonus 0.5,
    url_match 0.25, freshness 0.0 (off until a timestamp source is
    wired). Method defaults: no cosine, k1 = 1.5, b = 0.75, default
    field weights.
    """

    title_match: float = 0.5
    phrase_bonus: float = 0.5
    url_match: float = 0.25
    freshness: float = 0.0
    freshness_halflife_days: float = 30.0
    cosine: bool = False
    k1: float = 1.5
    b: float = 0.75
    field_weights: FieldWeights | None = None

    def __post_init__(self) -> None:
        for name in ("title_match", "phrase_bonus", "url_match", "freshness"):
            value = getattr(self, name)
            if value < 0.0:
                raise ValueError(f"{name} weight must be >= 0")
        if self.freshness_halflife_days <= 0.0:
            raise ValueError("freshness_halflife_days must be > 0")
        if self.k1 < 0.0:
            raise ValueError("k1 must be >= 0")
        if not 0.0 <= self.b <= 1.0:
            raise ValueError("b must be within [0, 1]")
