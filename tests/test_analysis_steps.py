"""Chunk 2 tests: normalization, tokenizer, lowercasing, stop words.

Tokenizer expectations are the ADR 007 word policy written out verbatim;
the snapshot gate (20+ strings) is added in chunk 6. Values here are the
policy's documented examples, never implementation output.
"""

from __future__ import annotations

import pytest

from atlas.analysis.lowercase import LowercaseStep
from atlas.analysis.normalize import NormalizeStep
from atlas.analysis.steps import TextStep, TokenFilter, Tokenizer
from atlas.analysis.stopwords import ENGLISH_STOPWORDS, StopwordFilter
from atlas.analysis.tokenize import UnicodeTokenizer
from atlas.analysis.tokens import WordSpan

# --- NormalizeStep ---------------------------------------------------------


def test_normalize_is_nfkc() -> None:
    step = NormalizeStep()
    # Ligature fi -> fi
    assert step.apply("ﬁle") == "file"
    # Fullwidth Latin -> ASCII
    assert step.apply("\uff21\uff22\uff23") == "ABC"
    # Decomposed accent (e + combining acute) -> precomposed
    assert step.apply("cafe\u0301") == "caf\u00e9"
    # Already-normalized text is unchanged
    assert step.apply("hello world 42") == "hello world 42"


def test_normalize_deterministic() -> None:
    step = NormalizeStep()
    text = "Re\u0301sume\u0301 ﬁeld"
    assert step.apply(text) == step.apply(text)


# --- UnicodeTokenizer: the ADR 007 word policy -----------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        # Plain words and sentence punctuation are separators.
        ("The cat sat.", ["The", "cat", "sat"]),
        # Hyphenated compounds stay single tokens.
        ("state-of-the-art", ["state-of-the-art"]),
        # Internal apostrophes stay single tokens (ASCII and U+2019).
        ("don't", ["don't"]),
        ("l'oiseau", ["l'oiseau"]),
        ("don\u2019t", ["don\u2019t"]),
        # Leading/trailing punctuation never joins a token.
        ("--hello--", ["hello"]),
        ("(test!)", ["test"]),
        # Numbers are tokens as written.
        ("2026", ["2026"]),
        ("42", ["42"]),
        # Decimal point is not a word character: 3.14 splits.
        ("3.14", ["3", "14"]),
        # Underscore is a separator.
        ("_private", ["private"]),
        ("token_two", ["token", "two"]),
        # URLs are not special-cased (ADR 007).
        ("https://x.com/a?b=1", ["https", "x", "com", "a", "b", "1"]),
        # Emails are not special-cased (ADR 007).
        ("a@b.com", ["a", "b", "com"]),
        # Hyphen/apostrophe at a token edge does not join.
        ("-dash", ["dash"]),
        ("quote'", ["quote"]),
        ("word-'", ["word"]),
        # Unicode letters are word characters.
        ("café naïve", ["café", "naïve"]),
        # CJK ideographs are word characters (one token per run).
        ("中文", ["中文"]),
    ],
)
def test_tokenizer_word_policy(raw: str, expected: list[str]) -> None:
    spans = UnicodeTokenizer().tokenize(raw)
    assert [span.text for span in spans] == expected


def test_tokenizer_offsets_slice_back_to_text() -> None:
    raw = "The state-of-the-art don't broke!"
    for span in UnicodeTokenizer().tokenize(raw):
        assert raw[span.start : span.end] == span.text


def test_tokenizer_no_empty_or_underscore_tokens() -> None:
    spans = UnicodeTokenizer().tokenize("  ...  _ _  ---  ")
    assert spans == []


def test_tokenizer_deterministic() -> None:
    raw = "Mixed-Case Word don't 42 x=1"
    tokenizer = UnicodeTokenizer()
    assert tokenizer.tokenize(raw) == tokenizer.tokenize(raw)


# --- Protocol conformance --------------------------------------------------


def test_steps_satisfy_protocols() -> None:
    assert isinstance(NormalizeStep(), TextStep)
    assert isinstance(LowercaseStep(), TextStep)
    assert isinstance(UnicodeTokenizer(), Tokenizer)
    assert isinstance(StopwordFilter("en"), TokenFilter)


# --- LowercaseStep ---------------------------------------------------------


def test_lowercase_simple() -> None:
    step = LowercaseStep()
    assert step.apply("The CAT") == "the cat"
    assert step.apply("STRASSE") == "strasse"
    assert step.apply("") == ""


# --- StopwordFilter --------------------------------------------------------


def test_stopword_filter_drops_and_keeps() -> None:
    filt = StopwordFilter("en")
    assert filt.keep(WordSpan("the", 0, 3)) is False
    assert filt.keep(WordSpan("cats", 0, 4)) is True
    assert filt.keep(WordSpan("CATS", 0, 4)) is True


def test_stopword_filter_case_insensitive_on_input() -> None:
    filt = StopwordFilter("en")
    assert filt.keep(WordSpan("The", 0, 3)) is False
    assert filt.keep(WordSpan("ARE", 0, 3)) is False


def test_unknown_language_keeps_everything() -> None:
    filt = StopwordFilter("xx")
    assert filt.keep(WordSpan("the", 0, 3)) is True
    assert filt.language == "xx"


def test_english_stopword_list_is_frozen_and_substantial() -> None:
    assert isinstance(ENGLISH_STOPWORDS, frozenset)
    # A curated list, not a toy: at least 100 entries.
    assert len(ENGLISH_STOPWORDS) >= 100
    for word in ("the", "a", "on", "in", "are"):
        assert word in ENGLISH_STOPWORDS
