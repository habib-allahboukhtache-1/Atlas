"""Exponential backoff with jitter (Phase 8, ADR 022).

Retry delay after attempt ``n`` (1-based)::

    delay = min(cap, base * 2 ** (n - 1))
    jittered = delay * (1 - jitter + jitter * 2 * r)      r in [0, 1)

``r`` comes from a ``random.Random`` instance: seeded in tests for
exact values, unseeded in production (jitter keeps a fleet of
retrying workers from stampeding a domain in lockstep). With
``jitter = 0`` the delay is exactly ``delay``.
"""

from __future__ import annotations

import random
from dataclasses import dataclass

__all__ = ["BackoffPolicy"]


@dataclass(frozen=True, slots=True)
class BackoffPolicy:
    """Retry delays: exponential, capped, jittered."""

    base_seconds: float = 1.0
    cap_seconds: float = 60.0
    jitter: float = 0.2
    seed: int | None = None

    def __post_init__(self) -> None:
        if self.base_seconds <= 0:
            raise ValueError(f"base_seconds must be positive, got {self.base_seconds}")
        if self.cap_seconds < self.base_seconds:
            raise ValueError("cap_seconds must be >= base_seconds")
        if not 0.0 <= self.jitter <= 1.0:
            raise ValueError(f"jitter must be in [0, 1], got {self.jitter}")

    def delay_for_attempt(self, attempt: int, rng: random.Random | None = None) -> float:
        """Seconds to wait before retrying after failed ``attempt`` (1-based)."""
        if attempt < 1:
            raise ValueError(f"attempt must be >= 1, got {attempt}")
        delay = min(self.cap_seconds, self.base_seconds * 2.0 ** (attempt - 1))
        if self.jitter == 0.0:
            return delay
        generator = rng if rng is not None else random.Random(self.seed)
        r = generator.random()
        return delay * (1.0 - self.jitter + self.jitter * 2.0 * r)
