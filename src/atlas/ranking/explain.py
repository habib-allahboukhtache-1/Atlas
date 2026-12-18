"""Explain-mode value types (ADR 011 § 3).

An :class:`Explanation` is an ordered tuple of :class:`ScoreComponent` -
one per scored (term, field) contribution and one per fired signal. A
result's ``score`` is *defined as* ``math.fsum`` of the component values,
so the breakdown sums to the score exactly, not approximately; every
method's tests assert that invariant.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable

__all__ = ["Explanation", "ScoreComponent"]


@dataclass(frozen=True, slots=True)
class ScoreComponent:
    """One named, valued line of a score breakdown.

    ``name`` identifies the line (``cat@body`` for a term contribution,
    ``title_match`` for a signal); ``detail`` is a human-readable
    trace (frequencies, fractions, ages) for Phase 6 rendering.
    """

    name: str
    value: float
    detail: str


@dataclass(frozen=True, slots=True)
class Explanation:
    """The full breakdown of one result's score."""

    components: tuple[ScoreComponent, ...]

    @property
    def total(self) -> float:
        """``math.fsum`` of component values - the result's score."""
        return math.fsum(component.value for component in self.components)

    def render(self) -> str:
        """Human-readable breakdown, one line per component."""
        lines = [
            f"{component.name}: {component.value:+.6f}  ({component.detail})"
            for component in self.components
        ]
        lines.append(f"total: {self.total:+.6f}")
        return "\n".join(lines)

    @classmethod
    def of(cls, components: Iterable[ScoreComponent]) -> Explanation:
        """Build from any iterable of components."""
        return cls(tuple(components))
