"""Chunk 5 tests: language detection and segmentation (ADR 007).

Language detection is the ADR 007 two-signal scorer: a Unicode script
gate (Latin share >= 0.5, because the candidate stop-word lists are
Latin-script languages) plus function-word hit rates over the frozen
en/fr/de/es sets. Ties and low confidence resolve to ``und``. Every
expected value below is hand-computed from those rules and the exact set
contents in ``stopwords.py``.

Segmentation is line- and punctuation-based: the sentence rule needs a
whitespace gap, an uppercase/opening-quote lookahead, and a small
abbreviation guard; the heading rule is a line predicate.
"""

from __future__ import annotations

import pytest

from atlas.analysis.language import LanguageDetection, detect_language
from atlas.analysis.segment import HeadingSplitter, Segment, SentenceSplitter

# --- Language detection: function-word signal --------------------------------


@pytest.mark.parametrize(
    ("text", "language"),
    [
        # en: 'the' x2, 'and' -> en hits 3 of 3 total hits.
        ("the cat and the dog and the sun", "en"),
        # fr: 'le','et','la' hit fr; 'la' also hits es -> fr 3, es 1, conf 0.75.
        ("le chat et la souris", "fr"),
        # de: 'und','die','der','ist' -> de 4, no other hits.
        ("und die der ist", "de"),
        # es: 'la','y','con' hit es; 'la' also hits fr -> es 3, fr 1, conf 0.75.
        ("la gata y con el perro", "es"),
    ],
)
def test_detects_supported_languages(text: str, language: str) -> None:
    result = detect_language(text)
    assert result.language == language
    assert result.confidence >= 0.5


@pytest.mark.parametrize(
    "text",
    [
        "",  # nothing to score
        "42 7 1999",  # no cased characters at all
        "the le chat",  # en/fr/es each hit once -> three-way tie -> und
        "lorem ipsum dolor",  # no function-word hits anywhere
    ],
)
def test_ambiguous_or_unscoreable_text_is_und(text: str) -> None:
    assert detect_language(text).language == "und"
    assert detect_language(text).confidence == pytest.approx(0.0)


@pytest.mark.parametrize(
    "text",
    [
        "\u043f\u0440\u0438\u0432\u0435\u0442 \u043c\u0438\u0440",  # Cyrillic only
        "\u043f\u0440\u0438\u0432\u0435\u0442 the",  # Cyrillic majority -> gate fails
        "\u4f60\u597d\u4e16\u754c",  # Han only
        "\u3053\u3093\u306b\u3061\u306f",  # Hiragana only
    ],
)
def test_non_latin_scripts_are_und(text: str) -> None:
    # Candidates are Latin-script languages; the script gate says und
    # before any function-word scoring happens.
    assert detect_language(text).language == "und"


def test_accented_latin_counts_as_latin() -> None:
    # 'caf\u00e9 et le cr\u00e8me': et, le hit fr -> fr wins, Latin gate passes.
    result = detect_language("caf\u00e9 et le cr\u00e8me")
    assert result.language == "fr"


def test_detection_is_deterministic() -> None:
    text = "the cat and the dog"
    first = detect_language(text)
    assert first == detect_language(text)
    assert first == LanguageDetection("en", 1.0)


# --- Sentence splitting -------------------------------------------------------


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Hello there. How are you? I'm fine.", ["Hello there.", "How are you?", "I'm fine."]),
        # Abbreviation guard: 'Mr.' does not end a sentence.
        ("Mr. Smith went home. It rained.", ["Mr. Smith went home.", "It rained."]),
        # Decimal numbers never split (no whitespace gap after the dot).
        ("Value is 3.14 today. Done!", ["Value is 3.14 today.", "Done!"]),
        # Stacked terminators stay in one sentence.
        ("Wait \u2014 what?!", ["Wait \u2014 what?!"]),
        # Closing quotes belong to the sentence they close.
        ('He said "go now." Then left.', ['He said "go now."', "Then left."]),
        # 'One.' is a boundary (gap + uppercase); 'Two.Three' is not
        # (no whitespace gap after the dot).
        ("One. Two.Three", ["One.", "Two.Three"]),
        # No terminator at all -> the whole text is one sentence.
        ("no terminator here", ["no terminator here"]),
        # Empty text has no sentences.
        ("", []),
        # Sentences are stripped of surrounding whitespace.
        ("  First.   Second.  ", ["First.", "Second."]),
    ],
)
def test_sentence_splitting(text: str, expected: list[str]) -> None:
    assert SentenceSplitter().split(text) == expected


def test_sentence_split_is_deterministic() -> None:
    text = "A. B! C?"
    assert SentenceSplitter().split(text) == SentenceSplitter().split(text)


# --- Heading splitting --------------------------------------------------------


def test_headings_and_body_segments() -> None:
    segments = HeadingSplitter().split("Introduction\nThis is body text.\nConclusion")
    assert segments == [
        Segment("Introduction", "heading"),
        Segment("This is body text.", "text"),
        Segment("Conclusion", "heading"),
    ]


def test_heading_may_end_with_a_colon() -> None:
    segments = HeadingSplitter().split("Chapter 1: The Beginning")
    assert segments == [Segment("Chapter 1: The Beginning", "heading")]


def test_long_line_is_not_a_heading() -> None:
    long_line = " ".join(f"word{i}" for i in range(13))  # 13 words > 12-word cap
    segments = HeadingSplitter().split(long_line)
    assert segments == [Segment(long_line, "text")]


def test_blank_lines_are_dropped_from_segments() -> None:
    # 'Body line.' carries a terminator, so it is text, not a heading.
    segments = HeadingSplitter().split("Title\n\n\nBody line.")
    assert segments == [Segment("Title", "heading"), Segment("Body line.", "text")]


def test_heading_split_is_deterministic() -> None:
    text = "Title\nbody.\nMore"
    assert HeadingSplitter().split(text) == HeadingSplitter().split(text)
