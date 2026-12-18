"""Lowercasing step (ADR 007, stage: lowercase).

Simple, deterministic ``str.lower()``: no locale-specific casing rules, no
case folding surprises beyond the Unicode standard. Applied after
normalization so NFKC and lowercasing compose in a fixed, tested order.
"""

from __future__ import annotations


class LowercaseStep:
    """``TextStep`` that lowercases text with ``str.lower()``."""

    name = "lowercase"

    def apply(self, text: str) -> str:
        """Return ``text.lower()``."""
        return text.lower()
