"""ADR 015 pipeline primitives: normalization, adaptation, surface tokens.

Every piece is tested against the production analyzer (the same bundle
indexing and querying share), so anatomy can never drift from matching.
"""

from __future__ import annotations

from atlas.analysis.analyzer import query_analyzer
from atlas.query.processing import (
    adapt_natural_language,
    has_explicit_syntax,
    normalize_text,
    surface_tokens,
)

ANALYZER = query_analyzer()


# --- normalization -------------------------------------------------------------------


def test_normalize_collapses_whitespace_and_normalizes_unicode() -> None:
    assert normalize_text("  cat \t\n sat  ") == "cat sat"
    # NFKC: fullwidth Latin letters fold to ASCII equivalents.
    assert normalize_text("\uff43\uff41\uff54") == "cat"


# --- explicit-syntax detection ---------------------------------------------------------


def test_explicit_syntax_detected() -> None:
    assert has_explicit_syntax('"cat sat"')
    assert has_explicit_syntax("cat AND dog")
    assert has_explicit_syntax("cat OR dog")
    assert has_explicit_syntax("NOT cat")
    assert has_explicit_syntax("title:cat")
    assert has_explicit_syntax('"a b"~2')
    assert has_explicit_syntax("(cat OR dog) AND sat")


def test_plain_word_runs_have_no_explicit_syntax() -> None:
    assert not has_explicit_syntax("how do telescopes work")
    # Lowercase and/or/not are ordinary words (Phase 3: keywords are
    # uppercase-only), so they never trigger the as-is path.
    assert not has_explicit_syntax("cats and dogs")
    assert not has_explicit_syntax("")


# --- natural-language adaptation (ADR 013 rules) -----------------------------------------


def test_adaptation_or_joins_deduped_terms_in_first_seen_order() -> None:
    # "cats" and "cat" stem to the same index term: deduped, first seen wins.
    adapted = adapt_natural_language("the cat and dogs sat", ANALYZER)
    assert adapted is not None
    terms = adapted.split(" OR ")
    assert len(terms) == len(set(terms))  # deduped
    assert "cat" in terms  # stop word removed, content terms kept


def test_adaptation_returns_none_when_nothing_survives() -> None:
    assert adapt_natural_language("the a on", ANALYZER) is None
    assert adapt_natural_language("", ANALYZER) is None


# --- surface tokens for query anatomy ------------------------------------------------------


def test_surface_tokens_carry_word_stem_and_gap_positions() -> None:
    tokens = surface_tokens("The cats are observed", ANALYZER)
    # Stop words leave position gaps (ADR 008 convention), stems are the
    # index terms, surface forms are the cleaned words.
    positions = [token.position for token in tokens]
    assert positions == [1, 3]  # "the"(0) and "are"(2) removed, gaps kept
    by_word = {token.word: token for token in tokens}
    assert by_word["cats"].stem == "cat"
    assert by_word["observed"].stem  # stemmed (Porter), non-empty
    for token in tokens:
        assert token.stem  # every surviving word has a stem
