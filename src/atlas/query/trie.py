"""Term trie for autocomplete (ADR 015).

Prefix completions over the index vocabulary, ranked by document
frequency (what people search for comes first), then alphabetically
for determinism. Built from the same :class:`Vocabulary` snapshot as
the spellchecker, so completions and corrections never disagree.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atlas.query.vocabulary import Vocabulary

__all__ = ["TermTrie"]


@dataclass(slots=True)
class _TrieNode:
    children: dict[str, _TrieNode] = field(default_factory=dict)
    document_frequency: int | None = None  # set on word-ending nodes


class TermTrie:
    """A prefix tree of vocabulary terms with ranked completion."""

    def __init__(self) -> None:
        self._root = _TrieNode()

    @classmethod
    def from_vocabulary(cls, vocabulary: Vocabulary) -> TermTrie:
        trie = cls()
        for term in vocabulary.terms:
            trie.insert(term, vocabulary.document_frequency.get(term, 0))
        return trie

    def insert(self, word: str, document_frequency: int = 0) -> None:
        if not word:
            return
        node = self._root
        for char in word:
            node = node.children.setdefault(char, _TrieNode())
        node.document_frequency = max(document_frequency, node.document_frequency or 0)

    def complete(self, prefix: str, limit: int) -> list[tuple[str, int]]:
        """Up to ``limit`` completions of ``prefix``, best first.

        Order: document frequency descending, then alphabetically.
        An empty prefix returns the highest-frequency terms (useful
        as "popular searches" before typing).
        """
        if limit <= 0:
            return []
        node = self._root
        for char in prefix:
            child = node.children.get(char)
            if child is None:
                return []
            node = child
        found: list[tuple[str, int]] = []
        self._collect(node, prefix, found)
        found.sort(key=lambda item: (-item[1], item[0]))
        return found[:limit]

    def _collect(self, node: _TrieNode, prefix: str, found: list[tuple[str, int]]) -> None:
        if node.document_frequency is not None:
            found.append((prefix, node.document_frequency))
        for char in sorted(node.children):
            self._collect(node.children[char], prefix + char, found)
