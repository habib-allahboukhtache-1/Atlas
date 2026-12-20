"""Query-type classification tests (Phase 7, ADR 021)."""

from __future__ import annotations

from atlas.evaluation.query_types import (
    AMBIGUOUS,
    NATURAL_LANGUAGE,
    RARE_TERMS,
    SHORT_KEYWORD,
    classify_all,
    classify_query,
)

# Vocabulary keys are index terms (stems), exactly what build_vocabulary stores.
VOCAB = {"telescop": 5, "survei": 12, "galaxi": 9, "quasar": 1, "adapt": 4, "optic": 3}


def test_short_keyword() -> None:
    result = classify_query("q1", "telescope survey", VOCAB)
    assert result.label == SHORT_KEYWORD
    assert result.terms == ("telescop", "survei")
    assert result.rarest_df == 5


def test_rare_terms_beats_natural_language() -> None:
    text = "how does a quasar survey with telescope adaptive optics work exactly ?"
    result = classify_query("q2", text, VOCAB)
    assert result.label == RARE_TERMS  # 'quasar' stems to 'quasar' with df 1
    assert result.rarest_df == 1


def test_natural_language_by_length() -> None:
    text = "galaxy survey telescope adaptive optics measure distant objects clearly today"
    result = classify_query("q3", text, VOCAB)
    assert result.label == NATURAL_LANGUAGE


def test_short_keyword_needs_no_question_shape() -> None:
    # A short query with no rare anchor and no question shape is keyword-like.
    assert classify_query("q8", "galaxy survey", VOCAB).label == SHORT_KEYWORD


def test_natural_language_question_shape() -> None:
    assert classify_query("q4", "how do telescopes work", VOCAB).label == NATURAL_LANGUAGE
    assert (
        classify_query("q5", "galaxy survey telescope adaptive optics?", VOCAB).label
        == NATURAL_LANGUAGE
    )


def test_ambiguous_default() -> None:
    result = classify_query("q6", "galaxy survey telescope adaptive", VOCAB)
    assert result.label == AMBIGUOUS


def test_unknown_terms_do_not_crash() -> None:
    result = classify_query("q7", "zzz unknown words entirely here", {})
    assert result.rarest_df is None
    assert result.label in {NATURAL_LANGUAGE, AMBIGUOUS}


def test_classify_all_preserves_order() -> None:
    results = classify_all([("a", "telescope"), ("b", "quasar survey?")], VOCAB)
    assert [r.query_id for r in results] == ["a", "b"]
