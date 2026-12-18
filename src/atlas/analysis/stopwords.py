"""Hand-rolled per-language stop-word lists (ADR 007).

Small curated frozen sets, versioned in code, deterministic by
construction. The filter is applied after tokenization; the reference
analyzer (``atlas.analysis.reference``) deliberately uses its own fixed
list instead, so Phase 0 math stays untouched.

Only English is complete in v2; the other lists are minimal seeds so
non-English languages are not silently treated as English. Adding words
to a list is a code change, never a runtime configuration.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atlas.analysis.tokens import WordSpan

ENGLISH_STOPWORDS: frozenset[str] = frozenset(
    {
        "a",
        "about",
        "above",
        "after",
        "again",
        "against",
        "all",
        "am",
        "an",
        "and",
        "any",
        "are",
        "as",
        "at",
        "be",
        "because",
        "been",
        "before",
        "being",
        "below",
        "between",
        "both",
        "but",
        "by",
        "can",
        "did",
        "do",
        "does",
        "doing",
        "down",
        "during",
        "each",
        "few",
        "for",
        "from",
        "further",
        "had",
        "has",
        "have",
        "having",
        "he",
        "her",
        "here",
        "hers",
        "herself",
        "him",
        "himself",
        "his",
        "how",
        "i",
        "if",
        "in",
        "into",
        "is",
        "it",
        "its",
        "itself",
        "just",
        "me",
        "more",
        "most",
        "my",
        "myself",
        "no",
        "nor",
        "not",
        "now",
        "of",
        "off",
        "on",
        "once",
        "only",
        "or",
        "other",
        "our",
        "ours",
        "ourselves",
        "out",
        "over",
        "own",
        "s",
        "same",
        "shan",
        "she",
        "should",
        "so",
        "some",
        "such",
        "t",
        "than",
        "that",
        "the",
        "their",
        "theirs",
        "them",
        "themselves",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "to",
        "too",
        "under",
        "until",
        "up",
        "very",
        "was",
        "we",
        "were",
        "what",
        "when",
        "where",
        "which",
        "while",
        "who",
        "whom",
        "why",
        "will",
        "with",
        "would",
        "you",
        "your",
        "yours",
        "yourself",
        "yourselves",
    }
)

FRENCH_STOPWORDS: frozenset[str] = frozenset(
    {
        "au",
        "aux",
        "avec",
        "ce",
        "les",
        "leur",
        "des",
        "du",
        "et",
        "je",
        "la",
        "le",
        "ma",
        "mais",
        "me",
        "mes",
        "mon",
        "ne",
        "ou",
        "par",
        "pas",
        "pour",
        "qu",
        "se",
        "ses",
        "son",
        "sur",
        "ta",
        "tes",
        "ton",
        "tu",
        "un",
        "une",
    }
)

GERMAN_STOPWORDS: frozenset[str] = frozenset(
    {
        "aber",
        "alle",
        "als",
        "auch",
        "auf",
        "aus",
        "bei",
        "da",
        "damit",
        "den",
        "der",
        "des",
        "die",
        "dies",
        "doch",
        "dass",
        "er",
        "es",
        "für",
        "gegen",
        "hat",
        "hatte",
        "ich",
        "ihm",
        "ihn",
        "ihre",
        "im",
        "in",
        "ist",
        "ja",
        "je",
        "kann",
        "man",
        "mir",
        "mit",
        "nach",
        "nicht",
        "nun",
        "oder",
        "so",
        "über",
        "und",
        "uns",
        "von",
        "vor",
        "war",
        "was",
        "wenn",
        "wie",
        "wir",
        "zu",
        "zum",
    }
)

SPANISH_STOPWORDS: frozenset[str] = frozenset(
    {
        "al",
        "las",
        "los",
        "con",
        "de",
        "del",
        "en",
        "es",
        "la",
        "le",
        "no",
        "por",
        "que",
        "se",
        "sus",
        "un",
        "una",
        "y",
    }
)

STOPWORDS_BY_LANGUAGE: dict[str, frozenset[str]] = {
    "en": ENGLISH_STOPWORDS,
    "fr": FRENCH_STOPWORDS,
    "de": GERMAN_STOPWORDS,
    "es": SPANISH_STOPWORDS,
}


class StopwordFilter:
    """``TokenFilter`` that drops spans whose (lowercased) text is a stop word.

    Unknown languages keep everything: a missing list never silently
    deletes content.
    """

    name = "stopwords"

    def __init__(self, language: str) -> None:
        """Bind the filter to one language's frozen stop-word list."""
        self._language = language
        self._stopwords: frozenset[str] = STOPWORDS_BY_LANGUAGE.get(language, frozenset())

    @property
    def language(self) -> str:
        """The language this filter was built for."""
        return self._language

    def keep(self, span: WordSpan) -> bool:
        """``True`` unless the span's text is a stop word in this language."""
        return span.text.lower() not in self._stopwords
