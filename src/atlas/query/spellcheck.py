"""BK-tree spelling correction over the index vocabulary (ADR 015).

Exact Levenshtein correction, chosen over symmetric-delete because it
needs no n-gram index structure and stays exact at this vocabulary
scale (tens of thousands of terms). Every correction is metadata: the
caller keeps the original query and the response says what changed.

Rules :class:`SpellChecker` enforces:

- a term already in the vocabulary is never "corrected";
- a correction is returned only when a candidate exists within
  ``max_distance``;
- ties break by higher document frequency, then alphabetically -
  deterministic and biased toward terms people actually use.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atlas.query.vocabulary import Vocabulary

__all__ = ["BKMatch", "BKTree", "SpellChecker", "levenshtein"]


def levenshtein(a: str, b: str) -> int:
    """Edit distance (insertions, deletions, substitutions), each cost 1.

    Classic two-row dynamic program; validated against hand-computed
    values in the tests (AGENTS.md rule 2).
    """
    if a == b:
        return 0
    if not a:
        return len(b)
    if not b:
        return len(a)
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, start=1):
        current = [i]
        for j, char_b in enumerate(b, start=1):
            substitution = previous[j - 1] + (char_a != char_b)
            deletion = previous[j] + 1
            insertion = current[j - 1] + 1
            current.append(min(substitution, deletion, insertion))
        previous = current
    return previous[-1]


@dataclass(frozen=True, slots=True)
class BKMatch:
    """One BK-tree hit: the word and its distance from the query word."""

    word: str
    distance: int
    document_frequency: int


@dataclass(slots=True)
class _BKNode:
    word: str
    document_frequency: int
    edges: dict[int, _BKNode] = field(default_factory=dict)


class BKTree:
    """Burkhard-Keller tree over a word set with bounded-distance search.

    Children hang off edges labeled by distance; a search for ``word``
    within ``max_distance`` visits only nodes whose edge label lies in
    ``[d - max_distance, d + max_distance]`` for ``d = distance(word,
    node)`` - the triangle-inequality pruning that makes BK-trees fast.
    """

    def __init__(self) -> None:
        self._root: _BKNode | None = None
        self._size = 0

    def __len__(self) -> int:
        return self._size

    def insert(self, word: str, document_frequency: int = 0) -> None:
        node = _BKNode(word=word, document_frequency=document_frequency)
        if self._root is None:
            self._root = node
            self._size += 1
            return
        current = self._root
        while True:
            distance = levenshtein(word, current.word)
            if distance == 0:
                # Duplicate word: keep the higher document frequency.
                if document_frequency > current.document_frequency:
                    current.document_frequency = document_frequency
                return
            child = current.edges.get(distance)
            if child is None:
                current.edges[distance] = node
                self._size += 1
                return
            current = child

    def search(self, word: str, max_distance: int) -> list[BKMatch]:
        """All words within ``max_distance``, best first.

        Order: distance ascending, then document frequency descending,
        then alphabetically - deterministic at every step.
        """
        if self._root is None or max_distance < 0:
            return []
        found: list[BKMatch] = []
        stack = [self._root]
        while stack:
            node = stack.pop()
            distance = levenshtein(word, node.word)
            if distance <= max_distance:
                found.append(
                    BKMatch(
                        word=node.word,
                        distance=distance,
                        document_frequency=node.document_frequency,
                    )
                )
            low = max(0, distance - max_distance)
            high = distance + max_distance
            for edge in range(low, high + 1):
                child = node.edges.get(edge)
                if child is not None:
                    stack.append(child)
        found.sort(key=lambda match: (match.distance, -match.document_frequency, match.word))
        return found


class SpellChecker:
    """Correct one term at a time against a :class:`Vocabulary`."""

    def __init__(self, vocabulary: Vocabulary, max_distance: int = 2) -> None:
        self._tree = BKTree()
        for term in vocabulary.terms:
            self._tree.insert(term, vocabulary.document_frequency.get(term, 0))
        self._known = vocabulary.terms
        self._max_distance = max_distance

    def is_known(self, term: str) -> bool:
        return term in self._known

    def suggest(self, term: str) -> str | None:
        """The best correction for ``term``, or None (see module rules)."""
        if self.is_known(term):
            return None
        matches = self._tree.search(term, self._max_distance)
        if not matches:
            return None
        return matches[0].word
