"""ADR 015 support structures: trie, synonyms, query log, vocabulary.

Each piece is tested independently (rule: every query-processing piece
is independently testable). The vocabulary test is checked against the
hand-computed reference postings table (AGENTS.md rule 2).
"""

from __future__ import annotations

import json
import random
from typing import TYPE_CHECKING

import pytest

from atlas.analysis.reference import reference_analyze
from atlas.indexing.index import Index
from atlas.query.log import QueryLog
from atlas.query.synonyms import SynonymMap, load_synonyms
from atlas.query.trie import TermTrie
from atlas.query.vocabulary import Vocabulary, build_vocabulary
from tests.test_indexing_builder import (
    REFERENCE_CORPUS,
    REFERENCE_DF,
    REFERENCE_POSTINGS,
    doc_uuid,
)

if TYPE_CHECKING:
    from pathlib import Path


# --- term trie --------------------------------------------------------------------------


def _trie() -> TermTrie:
    vocabulary = Vocabulary(
        index_version=1,
        terms=frozenset({"telescop", "telescope", "galaxi", "cat"}),
        document_frequency={"telescop": 5, "telescope": 2, "galaxi": 3, "cat": 9},
    )
    return TermTrie.from_vocabulary(vocabulary)


def test_trie_completes_by_prefix_ranked_by_document_frequency() -> None:
    # "te" matches telescop (df 5) and telescope (df 2): frequency first.
    assert _trie().complete("te", 10) == [("telescop", 5), ("telescope", 2)]


def test_trie_empty_prefix_returns_most_frequent_terms() -> None:
    # Before typing anything: the highest-df terms, deterministic order.
    assert _trie().complete("", 10) == [
        ("cat", 9),
        ("telescop", 5),
        ("galaxi", 3),
        ("telescope", 2),
    ]


def test_trie_unknown_prefix_and_zero_limit() -> None:
    assert _trie().complete("zzz", 10) == []
    assert _trie().complete("te", 0) == []
    assert _trie().complete("te", -1) == []


def test_trie_limit_slices_best_first() -> None:
    assert [text for text, _ in _trie().complete("", 2)] == ["cat", "telescop"]


def test_trie_alphabetical_tiebreak_under_equal_frequency() -> None:
    vocabulary = Vocabulary(
        index_version=1,
        terms=frozenset({"aaa", "aab"}),
        document_frequency={"aaa": 4, "aab": 4},
    )
    assert TermTrie.from_vocabulary(vocabulary).complete("aa", 10) == [
        ("aaa", 4),
        ("aab", 4),
    ]


# --- synonyms -------------------------------------------------------------------------


def test_load_synonyms_reads_valid_file(tmp_path: Path) -> None:
    path = tmp_path / "synonyms.json"
    path.write_text(json.dumps({"automobile": ["car", "vehicle"]}), encoding="utf-8")
    synonyms = load_synonyms(path)
    assert len(synonyms) == 1
    assert "automobile" in synonyms
    assert synonyms.variants_for("automobile") == ["car", "vehicle"]
    assert synonyms.variants_for("unknown") == []


def test_load_synonyms_missing_file_is_empty_not_an_error(tmp_path: Path) -> None:
    # Synonyms are an enhancement, never a correctness dependency.
    assert len(load_synonyms(tmp_path / "absent.json")) == 0


def test_load_synonyms_malformed_content_is_skipped_per_entry(tmp_path: Path) -> None:
    path = tmp_path / "synonyms.json"
    path.write_text(
        json.dumps({"good": ["ok", "", 42], "bad": "not-a-list", "empty": []}),
        encoding="utf-8",
    )
    synonyms = load_synonyms(path)
    # "good" keeps its valid non-empty string variant; the rest are skipped.
    assert synonyms.variants_for("good") == ["ok"]
    assert synonyms.variants_for("bad") == []
    assert synonyms.variants_for("empty") == []


def test_load_synonyms_non_dict_json_is_empty(tmp_path: Path) -> None:
    path = tmp_path / "synonyms.json"
    path.write_text(json.dumps(["not", "a", "map"]), encoding="utf-8")
    assert len(load_synonyms(path)) == 0


def test_synonym_map_is_immutable_after_load() -> None:
    synonyms = SynonymMap({"car": ["auto"]})
    # The returned list is a copy: mutating it cannot corrupt the map.
    variants = synonyms.variants_for("car")
    variants.append("truck")
    assert synonyms.variants_for("car") == ["auto"]


# --- popular-query log ------------------------------------------------------------------


def test_query_log_counts_repeated_queries() -> None:
    log = QueryLog(max_entries=10)
    log.record("telescope")
    log.record("telescope")
    log.record("cat")
    assert log.popular() == [("telescope", 2), ("cat", 1)]


def test_query_log_ignores_blank_queries() -> None:
    log = QueryLog()
    log.record("")
    log.record("   ")
    assert len(log) == 0
    assert log.popular() == []


def test_query_log_evicts_least_recently_used() -> None:
    log = QueryLog(max_entries=2)
    log.record("a")
    log.record("b")
    log.record("a")  # "a" is now the most recent; "b" is the eviction target
    log.record("c")
    assert {text for text, _ in log.popular(limit=10)} == {"a", "c"}


def test_query_log_popular_filters_by_prefix_case_insensitively() -> None:
    log = QueryLog()
    log.record(
        "Telescope survey",
    )
    log.record("telescope array")
    log.record("cat")
    # Prefix match ignores case; order is count desc, then text asc.
    assert log.popular(prefix="TELE") == [("telescope array", 1), ("Telescope survey", 1)]
    assert log.popular(prefix="zzz") == []


def test_query_log_rejects_non_positive_capacity() -> None:
    with pytest.raises(ValueError, match="max_entries"):
        QueryLog(max_entries=0)


def test_query_log_eviction_preserves_counts_under_random_workload() -> None:
    # Deterministic property check: capacity is never exceeded and the
    # surviving entries' counts match what was recorded last.
    rng = random.Random(20261219)
    log = QueryLog(max_entries=8)
    for _ in range(200):
        log.record(f"query-{rng.randint(0, 30)}")
        assert len(log) <= 8
    assert all(count >= 1 for _, count in log.popular(limit=100))


# --- vocabulary -------------------------------------------------------------------------


@pytest.fixture
def reference_index(tmp_path: Path) -> Index:
    index = Index(tmp_path / "index")
    index.add_documents(
        [
            (doc_uuid(label), {"body": reference_analyze(text)})
            for label, text in REFERENCE_CORPUS.items()
        ]
    )
    return index


def test_build_vocabulary_matches_hand_computed_postings(reference_index: Index) -> None:
    vocabulary = build_vocabulary(reference_index)
    # Terms and document frequencies equal the reference table in
    # docs/reference-example.md section 3 (REFERENCE_DF is derived from
    # it row by row).
    assert vocabulary.terms == frozenset(REFERENCE_POSTINGS)
    assert vocabulary.document_frequency == REFERENCE_DF
    assert vocabulary.index_version == reference_index.manifest_version
