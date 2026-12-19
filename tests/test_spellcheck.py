"""ADR 015: Levenshtein + BK-tree + SpellChecker, against hand-computed values.

Rule 2 of AGENTS.md: every algorithm is validated against reference
values computed by hand (here: classic edit-distance examples and a
brute-force oracle), never against the implementation's own output.
"""

from __future__ import annotations

import random

from atlas.query.spellcheck import BKMatch, BKTree, SpellChecker, levenshtein
from atlas.query.vocabulary import Vocabulary

# Hand-computed edit distances (classic reference pairs, each operation
# costing 1: insert, delete, substitute).
HAND_COMPUTED: list[tuple[str, str, int]] = [
    ("cat", "cat", 0),  # identical
    ("cat", "dog", 3),  # three substitutions
    ("flaw", "lawn", 2),  # delete f, substitute w->n
    ("kitten", "sitting", 3),  # e->i, i->g? (kitten->sitting: 3 ops)
    ("saturday", "sunday", 3),  # classic: satur->sun + day alignment
    ("", "abc", 3),  # empty vs three chars
    ("abc", "", 3),
    ("ab", "ba", 2),  # transposition costs two in Levenshtein
    ("caz", "cat", 1),  # one substitution (used by the pipeline tests)
]


def test_levenshtein_matches_hand_computed_values() -> None:
    for a, b, expected in HAND_COMPUTED:
        assert levenshtein(a, b) == expected, f"levenshtein({a!r}, {b!r})"
        # Symmetric by definition.
        assert levenshtein(b, a) == expected


def test_bk_tree_matches_brute_force_on_random_words() -> None:
    """The triangle-inequality pruning must never lose or gain a match."""
    rng = random.Random(20261219)
    alphabet = "abcde"
    words: set[str] = set()
    while len(words) < 60:
        words.add("".join(rng.choice(alphabet) for _ in range(rng.randint(2, 6))))

    tree = BKTree()
    for index, word in enumerate(sorted(words)):
        tree.insert(word, index)
    assert len(tree) == len(words)

    probes = sorted(words | {"xyz", "ab", "zzzzzz", "a"})
    for probe in probes:
        for max_distance in range(0, 4):
            expected = {word for word in words if levenshtein(probe, word) <= max_distance}
            found = {match.word for match in tree.search(probe, max_distance)}
            assert found == expected, f"probe={probe!r} d<={max_distance}"


def test_bk_tree_search_order_is_distance_then_df_then_alpha() -> None:
    tree = BKTree()
    tree.insert("cat", 5)  # distance 1 from "dat", df 5
    tree.insert("cot", 1)  # distance 2 (d->c, a->o), df 1
    tree.insert("dog", 50)  # distance 2 (a->o, t->g), df 50
    matches = tree.search("dat", 3)
    # cat first (distance 1); then the distance-2 pair ordered by df.
    assert [match.word for match in matches] == ["cat", "dog", "cot"]
    assert matches[0] == BKMatch(word="cat", distance=1, document_frequency=5)
    assert [(m.word, m.distance) for m in matches] == [("cat", 1), ("dog", 2), ("cot", 2)]


def test_bk_tree_duplicate_insert_keeps_higher_df() -> None:
    tree = BKTree()
    tree.insert("cat", 1)
    tree.insert("cat", 7)
    assert len(tree) == 1
    assert tree.search("cat", 0) == [BKMatch(word="cat", distance=0, document_frequency=7)]


def test_bk_tree_negative_distance_finds_nothing() -> None:
    tree = BKTree()
    tree.insert("cat", 1)
    assert tree.search("cat", -1) == []


def _checker(max_distance: int = 1) -> SpellChecker:
    vocabulary = Vocabulary(
        index_version=1,
        terms=frozenset({"cat", "cot", "bat", "sat"}),
        document_frequency={"cat": 5, "cot": 1, "bat": 1, "sat": 1},
    )
    return SpellChecker(vocabulary, max_distance=max_distance)


def test_spellchecker_never_corrects_a_known_term() -> None:
    checker = _checker()
    assert checker.is_known("cat")
    assert checker.suggest("cat") is None
    assert not checker.is_known("caz")


def test_spellchecker_ties_break_by_document_frequency() -> None:
    # "dat" is distance 1 from cat/bat/sat (cot is 2, out of range at
    # max_distance=1); cat has the highest df (5).
    assert _checker().suggest("dat") == "cat"


def test_spellchecker_ties_break_alphabetically() -> None:
    vocabulary = Vocabulary(
        index_version=1,
        terms=frozenset({"bat", "cat"}),
        document_frequency={"bat": 1, "cat": 1},
    )
    checker = SpellChecker(vocabulary, max_distance=1)
    # Both distance 1, both df 1 -> alphabetical order decides.
    assert checker.suggest("dat") == "bat"


def test_spellchecker_respects_max_distance() -> None:
    # "caz" is distance 1 from "cat": in range at 1, out of range at 0.
    assert _checker(max_distance=1).suggest("caz") == "cat"
    assert _checker(max_distance=0).suggest("caz") is None


def test_spellchecker_returns_none_when_nothing_is_close_enough() -> None:
    assert _checker().suggest("xyzzyq") is None


def test_spellchecker_distance_beats_document_frequency() -> None:
    vocabulary = Vocabulary(
        index_version=1,
        terms=frozenset({"cat", "dog"}),
        document_frequency={"cat": 1, "dog": 50},
    )
    checker = SpellChecker(vocabulary, max_distance=2)
    # "dat": cat is distance 1 (df 1), dog is distance 2 (df 50).
    # Distance is the primary key: cat wins despite the tiny df.
    assert checker.suggest("dat") == "cat"
