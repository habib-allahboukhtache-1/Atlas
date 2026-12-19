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
    process_query,
    surface_tokens,
)
from atlas.query.spellcheck import SpellChecker
from atlas.query.synonyms import SynonymMap
from atlas.query.vocabulary import Vocabulary

ANALYZER = query_analyzer()

# A tiny hand-built vocabulary: the analyzer stems "caz" -> "caz" and
# "cat"/"sat"/"mat" stay themselves, so corrections are predictable.
VOCAB = Vocabulary(
    index_version=1,
    terms=frozenset({"cat", "sat", "mat"}),
    document_frequency={"cat": 1, "sat": 1, "mat": 1},
)
CHECKER = SpellChecker(VOCAB, max_distance=1)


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


# --- the full pipeline (ADR 015) --------------------------------------------------------


def test_process_query_without_extras_is_the_adaptation() -> None:
    # No spellchecker, no synonyms: process_query must equal the plain
    # ADR 013 adaptation exactly (one implementation, two views).
    processed = process_query("the cat sat on", ANALYZER)
    assert processed is not None
    assert processed.effective == "cat OR sat"
    assert processed.corrections == ()
    assert processed.expansions == ()
    assert processed.effective == adapt_natural_language("the cat sat on", ANALYZER)


def test_process_query_corrects_unknown_stems_and_records_it() -> None:
    # "caz" stems to "caz", which is not an index term; distance 1 from
    # "cat" -> corrected, and the correction is visible metadata.
    processed = process_query("caz sat", ANALYZER, spellchecker=CHECKER)
    assert processed is not None
    assert processed.effective == "cat OR sat"
    assert [(c.original, c.corrected) for c in processed.corrections] == [("caz", "cat")]


def test_process_query_keeps_known_terms_untouched() -> None:
    processed = process_query("cat sat", ANALYZER, spellchecker=CHECKER)
    assert processed is not None
    assert processed.corrections == ()
    assert processed.effective == "cat OR sat"


def test_process_query_expands_synonyms_and_records_variants() -> None:
    synonyms = SynonymMap({"cat": ["mat"]})
    processed = process_query("cat", ANALYZER, synonyms=synonyms)
    assert processed is not None
    assert processed.effective == "cat OR mat"
    assert [(e.term, e.variants) for e in processed.expansions] == [("cat", ("mat",))]


def test_process_query_deduplicates_terms_and_hides_noop_expansions() -> None:
    synonyms = SynonymMap({"cat": ["mat"]})
    # "mat" is already in the query: the expansion adds nothing new, so
    # nothing is claimed in the response (variants = exactly what was added).
    processed = process_query("cat mat", ANALYZER, spellchecker=CHECKER, synonyms=synonyms)
    assert processed is not None
    assert processed.effective == "cat OR mat"
    assert processed.expansions == ()
    # Repeated surface words collapse to one term (first-seen order).
    repeated = process_query("cat cat", ANALYZER, spellchecker=CHECKER)
    assert repeated is not None
    assert repeated.effective == "cat"


def test_process_query_returns_none_when_nothing_survives() -> None:
    assert process_query("the a on", ANALYZER, spellchecker=CHECKER) is None
    assert process_query("", ANALYZER, synonyms=SynonymMap({"cat": ["mat"]})) is None
