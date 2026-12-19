"""The index vocabulary: terms with document frequencies (ADR 015).

One snapshot of every indexed term and how many documents carry it,
built from the live index. Spelling correction, autocomplete and
synonym filtering all read from a :class:`Vocabulary`, so they can
never disagree about what is "in" the index.

Snapshots are keyed by :attr:`Vocabulary.index_version` (the manifest
version): a caller rebuilds only when the index changed, and a stale
snapshot can never be used against a newer index.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atlas.indexing.index import Index

__all__ = ["Vocabulary", "build_vocabulary"]


@dataclass(frozen=True, slots=True)
class Vocabulary:
    """A point-in-time view of the index vocabulary.

    ``document_frequency[term]`` is the term's document frequency -
    the number of documents carrying it in *any* indexed field (max
    across fields, since one document may hold the term in several).
    """

    index_version: int
    terms: frozenset[str]
    document_frequency: dict[str, int]


def build_vocabulary(index: Index) -> Vocabulary:
    """Snapshot the vocabulary of ``index`` (union across all fields)."""
    stats = index.get_stats()
    frequencies: dict[str, int] = {}
    for field_name in sorted(stats.fields):
        for term in index.terms(field_name):
            df = index.document_frequency(field_name, term)
            if df > frequencies.get(term, 0):
                frequencies[term] = df
    return Vocabulary(
        index_version=index.manifest_version,
        terms=frozenset(frequencies),
        document_frequency=frequencies,
    )
