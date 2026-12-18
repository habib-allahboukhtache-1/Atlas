"""Chunk 2 tests: postings cursors and the Boolean/phrase evaluator.

Gate properties (docs/CURRENT_PHASE.md chunk 2):

1. **Reference semantics**: reference Q1 (``cat``) and Q2 (``cat dog``,
   implicit AND) evaluate to the hand-computed document sets, and phrase
   queries match exactly the sequences ``docs/reference-example.md`` § 2
   implies - including stop-word-aware phrase behavior.
2. **Skip-based AND == naive intersection** over seeded random corpora
   (multi-segment, with shadowing and tombstones in the mix).
3. **Skips are actually used**: decode counters prove the cursor jumps via
   the skip table instead of decoding the whole block.

Phrase cost semantics are ADR 010 § 4: order-preserving gap deviation
``sum |(p[i+1] - p[i]) - (q[i+1] - q[i])| <= slop``; slop 0 is the exact
phrase, gaps on both sides included.
"""

from __future__ import annotations

import random
import uuid
from typing import TYPE_CHECKING

import pytest

from atlas.analysis.analyzer import index_analyzer
from atlas.analysis.reference import build_reference_analyzer, reference_analyze
from atlas.indexing.index import Index
from atlas.query.ast import TermQuery
from atlas.query.parser import parse_query
from atlas.retrieval.boolean import BooleanEvaluator, phrase_matches
from atlas.retrieval.cursors import OwnedPostingsCursor
from tests.test_indexing_builder import REFERENCE_CORPUS, doc_uuid

if TYPE_CHECKING:
    from pathlib import Path

    from atlas.analysis.tokens import TokenStream


@pytest.fixture
def reference_index(tmp_path: Path) -> Index:
    """The 5-document reference corpus, one bulk commit (one segment)."""
    index = Index(tmp_path / "index")
    index.add_documents(
        [
            (doc_uuid(label), {"body": reference_analyze(text)})
            for label, text in REFERENCE_CORPUS.items()
        ]
    )
    return index


@pytest.fixture
def reference_evaluator(reference_index: Index) -> BooleanEvaluator:
    return BooleanEvaluator(reference_index, build_reference_analyzer())


def labels(
    docs: tuple[uuid.UUID, ...] | set[uuid.UUID],
    corpus: dict[str, str] | None = None,
) -> set[str]:
    """Map doc UUIDs back to corpus labels for readable assertions."""
    source = REFERENCE_CORPUS if corpus is None else corpus
    by_uuid = {doc_uuid(label): label for label in source}
    return {by_uuid[doc] for doc in docs}


# --- reference-example semantics ---------------------------------------------------


def test_reference_q1_single_term(reference_evaluator: BooleanEvaluator) -> None:
    # § 4: Q1 = cat matches D1, D2, D3.
    assert labels(reference_evaluator.evaluate(parse_query("cat"))) == {"D1", "D2", "D3"}


def test_reference_q2_implicit_and(reference_evaluator: BooleanEvaluator) -> None:
    # § 4: Q2 = "cat dog" (juxtaposition = AND) matches D2 only.
    assert labels(reference_evaluator.evaluate(parse_query("cat dog"))) == {"D2"}
    # The explicit form agrees.
    assert labels(reference_evaluator.evaluate(parse_query("cat AND dog"))) == {"D2"}


def test_or_union(reference_evaluator: BooleanEvaluator) -> None:
    assert labels(reference_evaluator.evaluate(parse_query("cat OR dog"))) == {"D1", "D2", "D3"}


def test_not_complement_over_live_docs(reference_evaluator: BooleanEvaluator) -> None:
    assert labels(reference_evaluator.evaluate(parse_query("NOT cat"))) == {"D4", "D5"}


def test_mixed_precedence_and_grouping(reference_evaluator: BooleanEvaluator) -> None:
    # (cat OR dog) AND NOT sat -> {D1,D2,D3} - {D1}
    assert labels(reference_evaluator.evaluate(parse_query("(cat OR dog) AND NOT sat"))) == {
        "D2",
        "D3",
    }
    # cat AND (dog OR sat): {D1,D2,D3} & ({D2} | {D1}) = {D1,D2}
    assert labels(reference_evaluator.evaluate(parse_query("cat AND (dog OR sat)"))) == {
        "D1",
        "D2",
    }
    # NOT (cat OR dog)
    assert labels(reference_evaluator.evaluate(parse_query("NOT (cat OR dog)"))) == {"D4", "D5"}


def test_stopword_only_term_matches_nothing(reference_evaluator: BooleanEvaluator) -> None:
    # ADR 011 § 5: "the" analyzes to nothing and matches no documents.
    assert reference_evaluator.evaluate(parse_query("the")) == ()
    assert labels(reference_evaluator.evaluate(parse_query("cat AND the"))) == set()


def test_cats_never_matches_cat(reference_evaluator: BooleanEvaluator) -> None:
    # § 3 note: no stemming in the reference analyzer.
    assert labels(reference_evaluator.evaluate(parse_query("cats"))) == {"D5"}


# --- phrases on the reference corpus -------------------------------------------------


def test_reference_phrase_exact(reference_evaluator: BooleanEvaluator) -> None:
    # D1 "cat sat mat": cat@0 sat@1 -> "cat sat" is exact.
    assert labels(reference_evaluator.evaluate(parse_query('"cat sat"'))) == {"D1"}
    # D2 "dog chased cat": the full sequence is exact.
    assert labels(reference_evaluator.evaluate(parse_query('"dog chased cat"'))) == {"D2"}
    # D3 "cat and cat played": "cat and cat" is exact.
    assert labels(reference_evaluator.evaluate(parse_query('"cat and cat"'))) == {"D3"}


def test_reference_phrase_near_miss_needs_slop(reference_evaluator: BooleanEvaluator) -> None:
    # D2 has dog@0 ... cat@2: query "dog cat" deviates by 1.
    assert labels(reference_evaluator.evaluate(parse_query('"dog cat"'))) == set()
    assert labels(reference_evaluator.evaluate(parse_query('"dog cat"~1'))) == {"D2"}


def test_reference_phrase_reversed_order_costs_deviation(
    reference_evaluator: BooleanEvaluator,
) -> None:
    # D2 is "dog chased cat" (dog@0, cat@2). Query "cat dog" (gap 1) must
    # pair cat@2 with a dog at position 3 - none exists, so the only pairing
    # deviates by |(0 - 2) - 1| = 3. The ADR 010 cost is total absolute
    # deviation, so this pins the formula exactly: slop < 3 rejects, slop 3
    # accepts (large slop can absorb reversals; Lucene-style reordering is
    # parked, see ADR 010 § 4).
    assert labels(reference_evaluator.evaluate(parse_query('"cat dog"'))) == set()
    assert labels(reference_evaluator.evaluate(parse_query('"cat dog"~2'))) == set()
    assert labels(reference_evaluator.evaluate(parse_query('"cat dog"~3'))) == {"D2"}


def test_phrase_with_missing_term_matches_nothing(reference_evaluator: BooleanEvaluator) -> None:
    assert reference_evaluator.evaluate(parse_query('"cat unicorn"')) == ()
    assert reference_evaluator.evaluate(parse_query('"unicorn cat"')) == ()


# --- stop-word gaps with the standard analyzer ------------------------------------------

GAP_CORPUS = {
    "gapped": "cat the sat",  # standard: cat@0, sat@2 (gap from removed "the")
    "adjacent": "cat sat",  # cat@0, sat@1
    "leading": "the cat sat",  # cat@1, sat@2
    "distractor": "cat bird sat",  # cat@0, bird@1, sat@2
}


@pytest.fixture
def gap_index(tmp_path: Path) -> Index:
    index = Index(tmp_path / "index")
    analyzer = index_analyzer()
    index.add_documents(
        [(doc_uuid(label), {"body": analyzer.analyze(text)}) for label, text in GAP_CORPUS.items()]
    )
    return index


@pytest.fixture
def gap_evaluator(gap_index: Index) -> BooleanEvaluator:
    # The query analyzer is the very same bundle as the index one (ADR 007).
    return BooleanEvaluator(gap_index, index_analyzer())


def test_stopword_gaps_are_symmetric(gap_evaluator: BooleanEvaluator) -> None:
    # Positions are minted pre-filter (ADR 008), so a removed stop word
    # leaves the same gap as any intervening word: "cat the sat" and
    # "cat bird sat" both index cat@0, sat@2 (gap 2). Query "cat the sat"
    # keeps that gap (cat@0, sat@2) - ADR 010 § 4 worked example - and
    # matches exactly the gap-2 texts at slop 0.
    assert labels(gap_evaluator.evaluate(parse_query('"cat the sat"')), GAP_CORPUS) == {
        "gapped",
        "distractor",
    }
    # Query "cat sat" (gap 1) matches adjacent and leading-stopword text, but
    # not the gap-2 texts at slop 0.
    assert labels(gap_evaluator.evaluate(parse_query('"cat sat"')), GAP_CORPUS) == {
        "adjacent",
        "leading",
    }
    # ... and matches all four once slop 1 absorbs the deviation.
    assert labels(gap_evaluator.evaluate(parse_query('"cat sat"~1')), GAP_CORPUS) == {
        "gapped",
        "adjacent",
        "leading",
        "distractor",
    }


def test_term_frequency_picks_best_occurrence_pair(tmp_path: Path) -> None:
    # Standard positions: "cat cat sat" indexes cat@[0,1], sat@2 - the
    # second cat pairs exactly with sat; "cat sat cat" indexes cat@[0,2],
    # sat@1 - the first cat pairs exactly. Both match at slop 0.
    corpus = {"twice": "cat cat sat", "spread": "cat sat cat"}
    index = Index(tmp_path / "tf-index")
    analyzer = index_analyzer()
    index.add_documents(
        [(doc_uuid(label), {"body": analyzer.analyze(text)}) for label, text in corpus.items()]
    )
    evaluator = BooleanEvaluator(index, analyzer)
    assert labels(evaluator.evaluate(parse_query('"cat sat"')), corpus) == {"twice", "spread"}


# --- fields ----------------------------------------------------------------------------


def test_field_qualified_term_and_phrase(tmp_path: Path) -> None:
    corpus = {"hit": "cat sat", "miss": "x"}
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    index.add_documents(
        [
            (
                doc_uuid("hit"),
                {"title": analyzer.analyze("cat sat"), "body": analyzer.analyze("x")},
            ),
            (
                doc_uuid("miss"),
                {"title": analyzer.analyze("x"), "body": analyzer.analyze("cat sat")},
            ),
        ]
    )
    evaluator = BooleanEvaluator(index, analyzer)
    assert labels(evaluator.evaluate(parse_query("title:cat")), corpus) == {"hit"}
    assert labels(evaluator.evaluate(parse_query("cat")), corpus) == {"miss"}
    assert labels(evaluator.evaluate(parse_query('title:"cat sat"')), corpus) == {"hit"}


def test_unknown_field_in_hand_built_ast_raises(reference_index: Index) -> None:
    evaluator = BooleanEvaluator(reference_index, build_reference_analyzer())
    with pytest.raises(KeyError, match="unknown field"):
        evaluator.evaluate(TermQuery(field="bogus", text="cat"))


# --- phrase_matches: the pure cost function ----------------------------------------------


def test_phrase_matches_exact_and_slop() -> None:
    assert phrase_matches([[0], [1]], [0, 1], 0)
    assert not phrase_matches([[0], [2]], [0, 1], 0)
    assert phrase_matches([[0], [2]], [0, 1], 1)
    assert not phrase_matches([[0], [3]], [0, 1], 1)


def test_phrase_matches_sums_deviations() -> None:
    # Gaps 1 and 2 against query gaps 1 and 1: total deviation 1.
    assert phrase_matches([[0], [1], [3]], [0, 1, 2], 1)
    assert not phrase_matches([[0], [1], [3]], [0, 1, 2], 0)


def test_phrase_matches_considers_all_occurrences() -> None:
    # cat@[0,5], sat@1: occurrence 0 pairs exactly even though 5 does not.
    assert phrase_matches([[0, 5], [1]], [0, 1], 0)
    # cat@5, sat@1: the only pairing targets 6, so the deviation is 5 -
    # slop 3 rejects, slop 5 accepts (order-preserving cost, ADR 010 § 4).
    assert not phrase_matches([[5], [1]], [0, 1], 3)
    assert phrase_matches([[5], [1]], [0, 1], 5)


def test_phrase_matches_rejects_misaligned_input() -> None:
    with pytest.raises(ValueError, match="align"):
        phrase_matches([[0], [1]], [0], 0)
    assert not phrase_matches([], [], 0)


# --- skip pointers and ownership ----------------------------------------------------------


def test_cursor_skip_pointers_are_actually_used(tmp_path: Path) -> None:
    # 300 documents, one bulk commit (one segment), every doc has "common".
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    docs = [
        (
            uuid.UUID(int=i),
            {"body": analyzer.analyze(f"common filler{i}")},
        )
        for i in range(300)
    ]
    index.add_documents(docs)
    pairs = index.posting_cursors("body", "common")
    assert len(pairs) == 1  # one bulk commit -> one segment
    position, cursor = pairs[0]
    assert position == 0
    target = uuid.UUID(int=200)
    assert index.owns(target)
    cursor.skip_to(target)
    collected = cursor.collect()
    # The skip jumped whole 128-entry groups: far fewer entries decoded than
    # the block holds, and the stream starts exactly at the target.
    assert cursor.groups_skipped >= 1
    assert cursor.entries_decoded < 300
    assert collected[0].doc == target
    assert all(posting.doc >= target for posting in collected)


def test_owned_cursor_merges_segments_in_uuid_order(tmp_path: Path) -> None:
    # Segment 1 owns A and B; segment 2 re-adds B (shadowing) and adds C.
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    doc_a, doc_b, doc_c = uuid.UUID(int=1), uuid.UUID(int=2), uuid.UUID(int=3)
    index.add_documents(
        [
            (doc_a, {"body": analyzer.analyze("shared alpha")}),
            (doc_b, {"body": analyzer.analyze("shared beta")}),
        ]
    )
    index.add_documents(
        [
            (doc_b, {"body": analyzer.analyze("shared gamma")}),
            (doc_c, {"body": analyzer.analyze("shared delta")}),
        ]
    )
    cursors = index.posting_cursors("body", "shared")
    assert len(cursors) == 2  # one per segment
    owned = OwnedPostingsCursor(cursors, index.winning_segment)
    # Each live document is emitted exactly once, from its winning segment:
    # doc_b's shadowed copy in segment 1 (content "beta") never surfaces.
    assert [posting.doc for posting in owned.collect()] == [doc_a, doc_b, doc_c]
    assert index.owns(doc_b)
    evaluator = BooleanEvaluator(index, analyzer)
    assert evaluator.evaluate(parse_query("beta")) == ()
    assert evaluator.evaluate(parse_query("gamma")) == (doc_b,)


def test_phrase_across_shadowed_segments_uses_live_positions(tmp_path: Path) -> None:
    # doc_b is re-added between commits: its shadowed copy said "beta gamma",
    # its live copy says "alpha beta". Phrase evaluation must see only the
    # live copy's positions.
    corpus = {"live_a": "beta gamma", "live_b": "alpha beta"}
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    index.add_documents(
        [
            (doc_uuid("live_a"), {"body": analyzer.analyze("beta gamma")}),
            (doc_uuid("live_b"), {"body": analyzer.analyze("beta gamma")}),
        ]
    )
    index.add_documents([(doc_uuid("live_b"), {"body": analyzer.analyze("alpha beta")})])
    evaluator = BooleanEvaluator(index, analyzer)
    assert labels(evaluator.evaluate(parse_query('"beta gamma"')), corpus) == {"live_a"}
    assert labels(evaluator.evaluate(parse_query('"alpha beta"')), corpus) == {"live_b"}
    assert labels(evaluator.evaluate(parse_query("beta")), corpus) == {"live_a", "live_b"}


def test_tombstoned_docs_leave_every_evaluation(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    doc = uuid.UUID(int=9)
    index.add_documents([(doc, {"body": analyzer.analyze("cat dog")})])
    index.add_documents([(uuid.UUID(int=10), {"body": analyzer.analyze("cat")})])
    assert index.delete(doc)
    evaluator = BooleanEvaluator(index, analyzer)
    assert evaluator.evaluate(parse_query("cat")) == (uuid.UUID(int=10),)
    assert evaluator.evaluate(parse_query("NOT cat")) == ()
    assert evaluator.evaluate(parse_query("dog")) == ()


# --- seeded random corpora: skip-based AND == naive intersection ---------------------------

WORDS = ["cat", "dog", "sat", "ran", "food", "water", "tree", "bird"]


def test_and_intersection_equals_naive_on_random_corpus(tmp_path: Path) -> None:
    rng = random.Random(20261218)
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    docs: list[tuple[uuid.UUID, dict[str, TokenStream]]] = []
    for i in range(120):
        body = " ".join(rng.choice(WORDS) for _ in range(rng.randint(2, 15)))
        docs.append((uuid.UUID(int=i), {"body": analyzer.analyze(body)}))
    # Two commits -> two segments, so the merge path is exercised too.
    index.add_documents(docs[:70])
    index.add_documents(docs[70:])

    def naive(term: str) -> set[uuid.UUID]:
        return {posting.doc for posting in index.postings("body", term)}

    for query in ("cat AND dog AND sat", "ran AND food AND bird", "cat AND water"):
        terms = query.split(" AND ")
        expected = set.intersection(*(naive(term) for term in terms))
        assert set(index.document_ids()) >= expected
        assert set(BooleanEvaluator(index, analyzer).evaluate(parse_query(query))) == expected, (
            f"query {query!r}"
        )


def test_and_with_absent_term_is_empty(tmp_path: Path) -> None:
    index = Index(tmp_path / "index")
    analyzer = build_reference_analyzer()
    index.add_documents([(uuid.UUID(int=1), {"body": analyzer.analyze("cat dog")})])
    evaluator = BooleanEvaluator(index, analyzer)
    assert evaluator.evaluate(parse_query("cat AND unicorn")) == ()
    assert evaluator.evaluate(parse_query('"cat unicorn"')) == ()


def test_evaluation_is_deterministic_and_sorted(reference_evaluator: BooleanEvaluator) -> None:
    first = reference_evaluator.evaluate(parse_query("cat OR dog OR sat"))
    second = reference_evaluator.evaluate(parse_query("cat OR dog OR sat"))
    assert first == second
    assert list(first) == sorted(first)
    assert labels(first) == {"D1", "D2", "D3"}
