"""Coarse language detection: stdlib heuristics, labels only (ADR 007).

Two deterministic signals, in order:

1. **Script gate.** The share of cased letters that are Latin must be at
   least 0.5. The candidate stop-word lists are Latin-script languages
   (en/fr/de/es), so Cyrillic/Greek/Arabic/CJK text is labeled ``und``
   before any scoring - we never guess a language we cannot filter.
2. **Function-word hit rates.** Distinct lowercase words are matched
   against the frozen en/fr/de/es stop-word sets; a language's score is
   its hit count. Confidence is the winner's share of all hits.

Ties (two languages with equal top scores) resolve to ``und``: the label
is a stop-word-list selector, and a wrong guess silently changes filter
behavior, so ambiguity stays ambiguous. No model downloads, no
``langdetect``/fastText (dependencies, version nondeterminism).
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from atlas.analysis.stopwords import STOPWORDS_BY_LANGUAGE

_WORD_RE = re.compile(r"[^\W_]+")

# Unicode ranges for the script profile (hand-listed; stdlib only).
_SCRIPT_RANGES: tuple[tuple[str, int, int], ...] = (
    ("latin", 0x0041, 0x024F),
    ("latin", 0x1E00, 0x1EFF),
    ("greek", 0x0370, 0x03FF),
    ("greek", 0x1F00, 0x1FF1),
    ("cyrillic", 0x0400, 0x04FF),
    ("arabic", 0x0600, 0x06FF),
    ("han", 0x4E00, 0x9FFF),
    ("hiragana", 0x3040, 0x309F),
    ("katakana", 0x30A0, 0x30FF),
    ("hangul", 0x1100, 0x11FF),
    ("hangul", 0xAC00, 0xD7AF),
)

_LATIN_MIN_SHARE = 0.5
_MIN_CONFIDENCE = 0.5
_CANDIDATES: tuple[str, ...] = ("en", "fr", "de", "es")


@dataclass(frozen=True, slots=True)
class LanguageDetection:
    """A label and how strongly the evidence supports it (0.0-1.0)."""

    language: str
    confidence: float


def _script_of(char: str) -> str | None:
    for name, start, end in _SCRIPT_RANGES:
        if start <= ord(char) <= end:
            return name
    return None


def _latin_share(text: str) -> float:
    """Share of cased letters that are Latin; 0.0 when there are none."""
    total = 0
    latin = 0
    for char in text:
        if not char.isalpha():
            continue
        total += 1
        if _script_of(char) == "latin":
            latin += 1
    return latin / total if total else 0.0


def detect_language(text: str) -> LanguageDetection:
    """Classify ``text`` as en/fr/de/es, or ``und`` when unsure."""
    if _latin_share(text) < _LATIN_MIN_SHARE:
        return LanguageDetection("und", 0.0)

    words = {match.group().lower() for match in _WORD_RE.finditer(text)}
    if not words:
        return LanguageDetection("und", 0.0)

    scores = {lang: len(words & STOPWORDS_BY_LANGUAGE[lang]) for lang in _CANDIDATES}
    total = sum(scores.values())
    if total == 0:
        return LanguageDetection("und", 0.0)

    best = max(scores.values())
    winners = [lang for lang in _CANDIDATES if scores[lang] == best]
    if len(winners) != 1:
        return LanguageDetection("und", 0.0)

    confidence = best / total
    if confidence < _MIN_CONFIDENCE:
        return LanguageDetection("und", 0.0)
    return LanguageDetection(winners[0], confidence)
