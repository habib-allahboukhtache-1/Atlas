"""Task A4: snippet generation and highlighting, against hand-computed values.

The reference sentence is the Phase 1 corpus line "The cat sat on the
mat." - its normalized form, token offsets and stems are hand-computed
from docs/reference-example.md and the AGENTS.md rule-2 contract:

    normalized:  "the cat sat on the mat."   (NFKC no-op, lowercased)
    tokens:      cat(pos 1, 4-7)  sat(pos 2, 8-11)  mat(pos 5, 19-22)
                 ("the"/"on" are stop words: filtered, positions gapped)

Every expected snippet below is derived from those numbers by hand.
The messy-document set (HTML residue, tabs, composed accents, 400-char
words, empty and stop-word-only bodies) is the dedicated A4 test set.
"""

from __future__ import annotations

import pytest

from atlas.analysis.analyzer import query_analyzer
from atlas.api.snippets import Highlight, Snippet, build_snippet, normalized_text, query_stems
from atlas.query.parser import parse_query

ANALYZER = query_analyzer()

REFERENCE_BODY = "The cat sat on the mat."
# Hand-computed from the table above.
REFERENCE_TEXT = "cat sat on the mat"  # slice between token boundaries 4..22


# --- the reference sentence ------------------------------------------------------------


def test_normalized_text_is_the_phase_2_offset_space() -> None:
    assert normalized_text(ANALYZER, REFERENCE_BODY) == "the cat sat on the mat."


def test_single_term_snippet_with_hand_computed_offsets() -> None:
    snippet = build_snippet(REFERENCE_BODY, frozenset({"cat"}), ANALYZER)
    # The slice runs from the first to the last token of the window; the
    # whole document fits the budget, so both flags are False. The leading
    # stop word and trailing period sit outside token boundaries and are
    # not included (parking lot: "snippet edge fidelity").
    assert snippet == Snippet(
        text=REFERENCE_TEXT,
        highlights=(Highlight(start=0, end=3),),  # "cat" at 4-7 minus base 4
        truncated_start=False,
        truncated_end=False,
    )


def test_two_term_snippet_offsets() -> None:
    snippet = build_snippet(REFERENCE_BODY, frozenset({"cat", "mat"}), ANALYZER)
    # "mat" at 19-22 minus base 4 -> 15-18; ranges ascend and never overlap.
    assert snippet.highlights == (Highlight(0, 3), Highlight(15, 18))
    for highlight in snippet.highlights:
        assert REFERENCE_TEXT[highlight.start : highlight.end] in {"cat", "mat"}


def test_tight_budget_pins_the_window_to_one_word() -> None:
    # Only "sat" is a hit; a 3-char budget cannot fold in a neighbour.
    snippet = build_snippet(REFERENCE_BODY, frozenset({"sat"}), ANALYZER, max_chars=3)
    assert snippet.text == "sat"
    assert snippet.highlights == (Highlight(0, 3),)
    assert snippet.truncated_start is True
    assert snippet.truncated_end is True


def test_snippet_is_deterministic() -> None:
    first = build_snippet(REFERENCE_BODY, frozenset({"cat"}), ANALYZER)
    second = build_snippet(REFERENCE_BODY, frozenset({"cat"}), ANALYZER)
    assert first == second


# --- query_stems: the engine's own term resolution -------------------------------------


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        ('cat AND (dog OR "hot lava")', {"cat", "dog", "hot", "lava"}),
        ("cat NOT dog", {"cat", "dog"}),  # polarity-free collection, by design
        ("title:cat", {"cat"}),  # field qualifier never leaks into the stem
        ("cat AND the", {"cat"}),  # a stop-word term analyzes to nothing
        ("telescop OR form", {"form", "telescop"}),  # re-resolving stems is stable
        ('"radio telescope"', {"radio", "telescop"}),  # phrase words are stemmed too
    ],
)
def test_query_stems(query: str, expected: set[str]) -> None:
    assert query_stems(parse_query(query), ANALYZER) == frozenset(expected)


# --- best passage selection --------------------------------------------------------------


def test_best_passage_skips_leading_filler() -> None:
    body = (
        "intro filler words here. " * 20
        + "The telescope launched in 1990. "
        + "outro filler. " * 20
    )
    snippet = build_snippet(body, frozenset({"telescop"}), ANALYZER)
    assert "telescope" in snippet.text
    assert snippet.truncated_start is True  # the hit is far from the top
    assert len(snippet.text) <= 280  # the budget holds for ordinary words
    for highlight in snippet.highlights:
        assert snippet.text[highlight.start : highlight.end] == "telescope"


def test_slices_always_start_and_end_on_token_boundaries() -> None:
    # The Phase 2 invariant, checked on a generated body: the snippet text
    # is exactly normalized[i:j] for token-boundary i and j.
    body = "alpha beta gamma " * 30 + "cat sat " + "delta epsilon " * 30
    normalized = normalized_text(ANALYZER, body)
    tokens = list(ANALYZER.analyze(body))
    starts = {token.start for token in tokens}
    ends = {token.end for token in tokens}
    snippet = build_snippet(body, frozenset({"cat"}), ANALYZER, max_chars=40)
    assert snippet.text
    assert any(normalized[index : index + len(snippet.text)] == snippet.text for index in starts)
    assert any(normalized[end - len(snippet.text) : end] == snippet.text for end in ends)


def test_no_hits_falls_back_to_the_leading_window() -> None:
    # A NOT-only match can reach a document without any query word in it:
    # the honest answer is the start of the document, unhighlighted.
    snippet = build_snippet("alpha beta gamma delta", frozenset({"zzz"}), ANALYZER, max_chars=11)
    assert snippet.text == "alpha beta"  # span(0..1)=10 fits, span(0..2)=16 does not
    assert snippet.highlights == ()
    assert snippet.truncated_start is False
    assert snippet.truncated_end is True


# --- the dedicated messy-document set ---------------------------------------------------


def test_messy_html_residue_is_stripped_not_emitted() -> None:
    # The analyzer's HTML policy (ADR 007) strips tags; <script> content
    # goes with the element. The snippet can never carry markup.
    body = "Look: <b>cat</b> and <script>alert(1)</script> ok"
    snippet = build_snippet(body, frozenset({"cat"}), ANALYZER, max_chars=50)
    assert snippet.text == "look: cat and ok"
    assert "<" not in snippet.text
    assert "script" not in snippet.text
    assert snippet.text[snippet.highlights[0].start : snippet.highlights[0].end] == "cat"


def test_messy_whitespace_is_normalized_but_offsets_still_hold() -> None:
    # Tabs collapse and blank lines drop inside the HTML-clean step (one
    # HTML policy for the whole system); offsets point into that text.
    body = "cat\t\tsat\n\n\nmat"
    snippet = build_snippet(body, frozenset({"cat"}), ANALYZER, max_chars=50)
    assert snippet.text == "cat sat\nmat"
    assert snippet.highlights == (Highlight(0, 3),)


def test_messy_composed_accent_offsets_live_in_normalized_space() -> None:
    # "e" + combining acute composes to one code point under NFKC, so the
    # raw body is 11 chars but the normalized text is 8 - and the offsets
    # (5-8 for "cat") are valid in the normalized space, which is the only
    # space snippets slice from.
    body = "cafe\u0301 cat"
    snippet = build_snippet(body, frozenset({"cat"}), ANALYZER)
    assert snippet.text == "caf\u00e9 cat"
    assert snippet.highlights == (Highlight(5, 8),)
    assert snippet.text[5:8] == "cat"


def test_messy_word_longer_than_the_budget_still_cuts_on_its_boundary() -> None:
    body = "cat " + "x" * 400
    snippet = build_snippet(body, frozenset({"cat"}), ANALYZER, max_chars=50)
    assert snippet.text == "cat"
    assert snippet.highlights == (Highlight(0, 3),)
    assert snippet.truncated_end is True  # the 400-char word follows


def test_messy_budget_below_one_word_is_a_word_not_a_fragment() -> None:
    # Word boundaries beat the budget, never the reverse.
    snippet = build_snippet("cat sat", frozenset({"cat"}), ANALYZER, max_chars=2)
    assert snippet.text == "cat"
    assert snippet.truncated_end is True


def test_messy_empty_body_is_an_honest_empty_snippet() -> None:
    snippet = build_snippet("", frozenset({"cat"}), ANALYZER)
    assert snippet.text == ""
    assert snippet.highlights == ()
    assert not snippet.truncated_start and not snippet.truncated_end


def test_messy_stopword_only_body_shows_its_text_unhighlighted() -> None:
    snippet = build_snippet("the a on", frozenset({"cat"}), ANALYZER)
    assert snippet.text == "the a on"  # no tokens: the leading-char fallback
    assert snippet.highlights == ()


def test_messy_mixed_case_comes_out_lowercased() -> None:
    # v0.1 slices the analyzer-normalized text (parking lot: snippet
    # casing); the highlight ranges stay exact either way.
    snippet = build_snippet("The CAT sat", frozenset({"cat"}), ANALYZER, max_chars=50)
    assert snippet.text == "cat sat"
    assert snippet.highlights == (Highlight(0, 3),)


def test_messy_hyphenated_and_punctuated_words_keep_their_spans() -> None:
    # The tokenizer keeps internal hyphens/apostrophes inside one token;
    # punctuation around words never enters a highlight range.
    body = "The state-of-the-art don't stop the cat, again!"
    snippet = build_snippet(body, frozenset({"cat"}), ANALYZER)
    assert "state-of-the-art" in snippet.text
    assert "don't" in snippet.text
    for highlight in snippet.highlights:
        assert snippet.text[highlight.start : highlight.end] == "cat"
    assert "cat," not in snippet.text  # the comma is outside the range
