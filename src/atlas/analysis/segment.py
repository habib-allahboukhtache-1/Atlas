"""Sentence and heading segmentation (ADR 007, Phase 2).

Deliberately rule-based and hand-computable; statistical segmenters are
parking-lot material. Two tools:

``SentenceSplitter``
    Ends a sentence at a run of ``.``/``!``/``?`` only when all of these
    hold: the run is followed by closing quotes/brackets (which belong to
    the sentence), then whitespace, then an uppercase letter or an
    opening quote/bracket. Three guards fall out of that rule: decimals
    (``3.14``) never split because there is no whitespace gap; tight typos
    (``Two.Three``) never split; and a small abbreviation set
    (``Mr.``/``Dr.``/...) blocks splits that a period alone would cause.

``HeadingSplitter``
    A line is a heading when it is non-empty, has at most 12 words, and
    contains no ``.``/``!``/``?`` (a trailing colon is fine). Coarse by
    design - it selects stop-word lists' neighbors, not document
    structure guarantees.

Both are pure functions of their input: deterministic, idempotent in
effect, and typed.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Final, Literal

_TERMINATORS: Final = ".!?"
_CLOSERS: Final = "\"')]»\u201d\u2019"
_OPENERS: Final = "\"'([«\u201c\u2018"
_WORD_RE: Final = re.compile(r"[^\W_]+")
_MAX_HEADING_WORDS: Final = 12
# Conservative guard list: periods inside these abbreviations are not
# sentence ends. Extend by code change, never at runtime.
_ABBREVIATIONS: Final[frozenset[str]] = frozenset(
    {
        "mr",
        "mrs",
        "ms",
        "dr",
        "prof",
        "sr",
        "jr",
        "st",
        "vs",
        "etc",
        "fig",
        "no",
    }
)


@dataclass(frozen=True, slots=True)
class Segment:
    """One line of text tagged ``heading`` or ``text``."""

    text: str
    kind: Literal["heading", "text"]


class SentenceSplitter:
    """Split text into sentences with the documented boundary rule."""

    name = "sentence_split"

    def split(self, text: str) -> list[str]:
        """Return the sentences of ``text``, whitespace-stripped, in order."""
        sentences: list[str] = []
        start = 0
        index = 0
        length = len(text)
        while index < length:
            char = text[index]
            if char not in _TERMINATORS:
                index += 1
                continue
            # Consume the whole terminator run (e.g. "?!" or "...").
            while index < length and text[index] in _TERMINATORS:
                index += 1
            # Closing quotes/brackets after the run belong to the sentence.
            while index < length and text[index] in _CLOSERS:
                index += 1
            # Abbreviation guard: look at the word the terminator sits in.
            if self._is_abbreviation(text, index):
                continue
            # Need a whitespace gap, then an uppercase letter or opener.
            probe = index
            while probe < length and text[probe].isspace():
                probe += 1
            saw_gap = probe > index
            if probe >= length:
                sentences.append(text[start:index].strip())
                start = index
                index = probe
                continue
            if saw_gap and (
                text[probe].istitle() or text[probe] in _OPENERS or text[probe].isupper()
            ):
                sentences.append(text[start:index].strip())
                start = index
            # Otherwise: not a boundary, keep scanning from the run's end.
        tail = text[start:].strip()
        if tail:
            sentences.append(tail)
        return sentences

    @staticmethod
    def _is_abbreviation(text: str, terminator_end: int) -> bool:
        """True when the word ending at ``terminator_end`` is an abbreviation."""
        cursor = terminator_end
        # Walk back over the closers and the terminator run to the word.
        while cursor > 0 and (text[cursor - 1] in _CLOSERS or text[cursor - 1] in _TERMINATORS):
            cursor -= 1
        if cursor == 0 or not (text[cursor - 1].isalnum() or text[cursor - 1] == "_"):
            return False
        word_end = cursor
        while cursor > 0 and (text[cursor - 1].isalnum() or text[cursor - 1] == "_"):
            cursor -= 1
        word = text[cursor:word_end].lower()
        return word in _ABBREVIATIONS


class HeadingSplitter:
    """Tag each non-empty line as a heading or body text."""

    name = "heading_split"

    def split(self, text: str) -> list[Segment]:
        """Return one ``Segment`` per non-empty line, in document order."""
        segments: list[Segment] = []
        for line in text.split("\n"):
            stripped = line.strip()
            if not stripped:
                continue
            words = _WORD_RE.findall(stripped)
            is_heading = len(words) <= _MAX_HEADING_WORDS and not any(
                char in _TERMINATORS for char in stripped
            )
            segments.append(Segment(stripped, "heading" if is_heading else "text"))
        return segments
