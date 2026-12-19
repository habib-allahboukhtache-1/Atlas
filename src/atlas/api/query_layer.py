"""The vocabulary-derived query structures, cached per index version.

ADR 015: the BK-tree, the autocomplete trie and the synonym map are
built from the index vocabulary and cached - rebuilt only when
:attr:`QueryLayer.index_version` (the manifest version, ADR 016) stops
matching the live index. A stale structure can never serve a newer
index, and a steady index never pays the rebuild cost.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from atlas.query.spellcheck import SpellChecker
from atlas.query.synonyms import SynonymMap, load_synonyms
from atlas.query.trie import TermTrie
from atlas.query.vocabulary import Vocabulary, build_vocabulary

if TYPE_CHECKING:
    from atlas.config import ApiSettings
    from atlas.indexing.index import Index

__all__ = ["QueryLayer"]


@dataclass(slots=True)
class QueryLayer:
    """One index version's worth of query-processing structures."""

    index_version: int
    vocabulary: Vocabulary
    spellchecker: SpellChecker | None
    trie: TermTrie | None
    synonyms: SynonymMap

    @classmethod
    def for_index(cls, index: Index, api: ApiSettings) -> QueryLayer:
        """Build every structure from the live index (feature-flag aware)."""
        vocabulary = build_vocabulary(index)
        spellchecker = (
            SpellChecker(vocabulary, api.spellcheck_max_distance)
            if api.spellcheck_enabled
            else None
        )
        trie = TermTrie.from_vocabulary(vocabulary) if api.autocomplete_enabled else None
        synonyms = (
            load_synonyms(api.synonyms_path)
            if api.synonyms_enabled and api.synonyms_path is not None
            else SynonymMap({})
        )
        return cls(
            index_version=index.manifest_version,
            vocabulary=vocabulary,
            spellchecker=spellchecker,
            trie=trie,
            synonyms=synonyms,
        )
