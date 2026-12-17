"""Shared pytest fixtures for the ATLAS test suite."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from atlas.config import AtlasSettings, isolated_settings

if TYPE_CHECKING:
    from collections.abc import Iterator


@dataclass(frozen=True)
class ReferenceCorpus:
    """The 5-document toy corpus defined in docs/reference-example.md."""

    docs: dict[str, list[str]]
    lengths: dict[str, int]
    avgdl: float
    doc_freq: dict[str, int]


@pytest.fixture
def reference_corpus() -> ReferenceCorpus:
    """Post-tokenization state of the reference corpus (no stopwords, no stemming).

    Analyzer rules are fixed in docs/reference-example.md section 2:
    lowercase, strip punctuation, remove {the, a, on, in, are}.
    """
    return ReferenceCorpus(
        docs={
            "D1": ["cat", "sat", "mat"],
            "D2": ["dog", "chased", "cat"],
            "D3": ["cat", "and", "cat", "played"],
            "D4": ["bird", "sang", "tree"],
            "D5": ["cats", "and", "dogs", "friends"],
        },
        lengths={"D1": 3, "D2": 3, "D3": 4, "D4": 3, "D5": 4},
        avgdl=3.4,
        doc_freq={
            "and": 2,
            "bird": 1,
            "cat": 3,
            "cats": 1,
            "chased": 1,
            "dog": 1,
            "dogs": 1,
            "friends": 1,
            "mat": 1,
            "played": 1,
            "sat": 1,
            "sang": 1,
            "tree": 1,
        },
    )


@pytest.fixture
def settings() -> Iterator[AtlasSettings]:
    """A default settings object, isolated from the developer environment."""
    yield isolated_settings()
