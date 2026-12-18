"""Chunk 6 tests: analyzer bundles, determinism, and the snapshot gate.

Snapshot expectations (the 20+ tricky strings of the Phase 2 exit gate)
are the standard analyzer's contract made literal: word policy from
ADR 007, stop words from the frozen English list, and stemming values
taken from Porter's rules - every stem here was cross-checked against
the author's compiled canonical reference implementation during chunk 3/6
(never against our own port's output, and never invented).
"""

from __future__ import annotations

import pytest

from atlas.analysis.analyzer import (
    Analyzer,
    build_standard_analyzer,
    get_analyzer,
    index_analyzer,
    query_analyzer,
)
from atlas.analysis.reference import build_reference_analyzer, reference_analyze
from atlas.analysis.tokens import TokenStream

# --- the snapshot gate: 24 tricky strings, literal expected streams ----------

SNAPSHOT_CASES: list[tuple[str, list[str]]] = [
    # URLs and emails are split on separators, not special-cased;
    # 'a' is a stop word. 'https' -> 'http' (step 1a strips a trailing
    # 's' preceded by a non-'s': the canonical Porter quirk).
    ("https://x.com/a?b=1", ["http", "x", "com", "b", "1"]),
    ("a@b.com", ["b", "com"]),
    # Internal hyphens glue; the stemmer passes the token through.
    ("state-of-the-art", ["state-of-the-art"]),
    # Internal ASCII apostrophe glues; pass-through for the stemmer.
    ("don't stop", ["don't", "stop"]),
    # Decimal points split numbers; 'is' is a stop word.
    ("3.14 is pi", ["3", "14", "pi"]),
    # Accents survive NFKC + lowercasing; stemmer passes non-ASCII.
    ("CAF\u00c9", ["caf\u00e9"]),
    # Stop words and case fold; cats/dogs -> cat/dog (1a).
    ("The CATS and the Dogs", ["cat", "dog"]),
    # Residual markup: block tags become breaks, text survives.
    ("<p>Hello <b>World</b></p>", ["hello", "world"]),
    # Entities decode; jerry -> jerri (step 1c, y after vowel).
    ("Tom &amp; Jerry", ["tom", "jerri"]),
    # running -> run (1b + doubled consonant); l/s/z never shrink.
    ("Running runners ran", ["run", "runner", "ran"]),
    # Hyphen token passes through; address is immune to 1a (ss).
    ("e-mail address", ["e-mail", "address"]),
    # Greek letter is a token; the stemmer passes it through.
    ("\u03c0 \u2248 3.14159", ["\u03c0", "3", "14159"]),
    # spaced -> space: 1b strips -ed, CVC + m=1 restores the -e.
    ("spaced gap", ["space", "gap"]),
    # Whitespace runs and blank lines collapse; no rules fire.
    ("MULTI   WORD\n\nspacer", ["multi", "word", "spacer"]),
    # Non-ASCII letters pass the stemmer untouched.
    ("caf\u00e9 na\u00efve r\u00e9sum\u00e9", ["caf\u00e9", "na\u00efve", "r\u00e9sum\u00e9"]),
    # Sentence periods split; 's' and 'a' are stop words; 'u' keeps
    # the length guard.
    ("U.S.A. rules", ["u", "rule"]),
    # Apostrophe token survives; 'a' dropped.
    ("it's a test", ["it's", "test"]),
    # Percent and ampersand are separators; ester -> -er stripped (m>1).
    ("100% cotton & polyester", ["100", "cotton", "polyest"]),
    # Multi-line text keeps document order.
    ("hello world\nfoo bar", ["hello", "world", "foo", "bar"]),
    # results -> result (1a + 5a); analyzed -> analyz (1b, m=3).
    ("The results are analyzed", ["result", "analyz"]),
    # snow: no rule fires.
    ("SNOW", ["snow"]),
    # Code snippet: calculate -> calcul (step 4, -ate, m=2).
    ("def calculate(x): return x * 2", ["def", "calcul", "x", "return", "x", "2"]),
    # The famous Porter quirks, pinned: gas -> ga, bus -> bu (1a
    # strips a trailing 's' after a non-'s').
    ("bus gas", ["bu", "ga"]),
    # Official vocabulary pair: ponies -> poni (1a, ies -> i).
    ("ponies", ["poni"]),
]


@pytest.mark.parametrize(("text", "expected"), SNAPSHOT_CASES)
def test_snapshot_gate(text: str, expected: list[str]) -> None:
    assert index_analyzer().analyze(text).texts == expected


def test_snapshot_gate_has_at_least_20_strings() -> None:
    # The exit gate requires 20+ tricky strings pinned as literal lists.
    assert len(SNAPSHOT_CASES) >= 20


# --- bundle identity: index and query cannot drift ----------------------------


def test_index_and_query_analyzers_are_the_same_object() -> None:
    assert index_analyzer() is query_analyzer()
    assert index_analyzer() is get_analyzer("standard")


def test_registry_is_stable_and_unknown_names_raise() -> None:
    with pytest.raises(KeyError):
        get_analyzer("no-such-analyzer")


def test_standard_analyzer_is_immutable_bundle() -> None:
    analyzer = build_standard_analyzer()
    assert isinstance(analyzer, Analyzer)
    assert analyzer.name == "standard"
    with pytest.raises(AttributeError):
        analyzer.name = "other"  # type: ignore[misc]


# --- reference bundle equals the monolithic reference function ---------------


@pytest.mark.parametrize(
    "text",
    [
        "The cat sat on the mat.",
        "A the is on mat, cat.",
        "In are mat cat the the a on in are",
        "",
    ],
)
def test_reference_bundle_matches_reference_analyze(text: str) -> None:
    bundle = build_reference_analyzer()
    assert bundle.analyze(text) == reference_analyze(text)
    assert get_analyzer("reference") is bundle or get_analyzer("reference").name == "reference"


# --- determinism: same input, byte-identical output ---------------------------


def test_same_input_yields_identical_streams_and_reprs() -> None:
    analyzer = index_analyzer()
    text = "The <b>results</b> were analyzed, and the cats hissed."
    first = analyzer.analyze(text)
    second = analyzer.analyze(text)
    assert first == second
    assert repr(first) == repr(second)


def test_independently_built_analyzers_agree() -> None:
    text = "Running runners were analyzed; cats and dogs."
    assert build_standard_analyzer().analyze(text) == build_standard_analyzer().analyze(text)


def test_stream_is_a_plain_tuple_subclass() -> None:
    stream = index_analyzer().analyze("the cats")
    assert isinstance(stream, TokenStream)
    assert isinstance(stream, tuple)
    # ADR 008: positions are minted BEFORE stop-word removal, so the
    # dropped 'the' leaves position 0 empty and 'cat' keeps position 1.
    assert stream.terms() == [("cat", 1)]


# --- position gaps (ADR 008) ----------------------------------------------------


def test_standard_analyzer_keeps_position_gaps_for_stop_words() -> None:
    # 'the'(0) and 'on'(2) are dropped; surviving tokens keep their
    # pre-filter numbers: cat@1, sat@3.
    assert index_analyzer().analyze("The cat on sat").terms() == [
        ("cat", 1),
        ("sat", 3),
    ]


def test_reference_bundle_still_uses_compact_positions() -> None:
    # The reference convention (post-removal numbering) is pinned by
    # equality with the monolithic reference analyzer.
    stream = get_analyzer("reference").analyze("The cat on sat")
    assert stream.terms() == [("cat", 0), ("sat", 1)]
    assert stream == reference_analyze("The cat on sat")
