"""Unicode normalization step (ADR 007, stage 1).

NFKC compatibility composition: ligatures (``fi`` -> ``fi``), fullwidth
forms (``ABC`` -> ``ABC``), and decomposed accents (``e`` + combining
acute -> ``e``-acute) all collapse to their canonical simple forms so
downstream steps see one spelling per word. Stdlib ``unicodedata`` only.
"""

from __future__ import annotations

import unicodedata


class NormalizeStep:
    """``TextStep`` that applies Unicode NFKC normalization."""

    name = "normalize"

    def apply(self, text: str) -> str:
        """Return the NFKC-normalized form of ``text``."""
        return unicodedata.normalize("NFKC", text)
