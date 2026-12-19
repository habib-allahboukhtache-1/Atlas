"""Shared pytest fixtures for the ATLAS test suite."""

from __future__ import annotations

import random
from dataclasses import dataclass
from typing import TYPE_CHECKING

import pytest

from atlas.analysis.reference import build_reference_analyzer
from atlas.config import AtlasSettings, isolated_settings
from atlas.indexing.index import Index
from tests.test_indexing_builder import doc_uuid

if TYPE_CHECKING:
    import uuid
    from collections.abc import Iterator
    from pathlib import Path

    from fastapi.testclient import TestClient

    from atlas.analysis.tokens import TokenStream
    from tests.evaluation_support import FixtureStack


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


RANDOM_VIEW_WORDS = ["cat", "dog", "sat", "ran", "food", "water", "tree", "bird"]
RANDOM_VIEW_FIELDS = ("title", "body", "url")


@pytest.fixture
def random_view(
    tmp_path: Path,
) -> tuple[Index, dict[str, dict[str, list[str]]]]:
    """A seeded multi-field corpus with two commits, a re-add and a delete.

    Returns the engine index plus the live view as plain token data
    (label -> field -> analyzed tokens), which independent naive
    implementations can score against.
    """
    rng = random.Random(20261218)
    analyzer = build_reference_analyzer()
    live: dict[str, dict[str, list[str]]] = {}
    docs: list[tuple[uuid.UUID, dict[str, TokenStream]]] = []
    labels = [f"doc{i:03d}" for i in range(60)]
    for label in labels:
        fields = {
            field: analyzer.analyze(
                " ".join(rng.choice(RANDOM_VIEW_WORDS) for _ in range(rng.randint(1, 8)))
            )
            for field in RANDOM_VIEW_FIELDS
        }
        live[label] = {field: stream.texts for field, stream in fields.items()}
        docs.append((doc_uuid(label), fields))
    index = Index(tmp_path / "index")
    index.add_documents(docs[:30])
    index.add_documents(docs[30:])
    # Shadow doc010 with new content, then tombstone doc020.
    new_body = analyzer.analyze("cat cat sat")
    index.add_documents([(doc_uuid("doc010"), {"body": new_body})])
    live["doc010"] = {"body": new_body.texts}
    index.delete(doc_uuid("doc020"))
    del live["doc020"]
    return index, live


@pytest.fixture
def stack(tmp_path: Path) -> Iterator[FixtureStack]:
    """The real fixture stack: ingested corpus + rebuilt index (API tests)."""
    from tests.evaluation_support import build_fixture_stack

    built = build_fixture_stack(tmp_path)
    yield built
    built.dispose()


@pytest.fixture
def client(stack: FixtureStack) -> Iterator[TestClient]:
    """A TestClient wired to the fixture stack via dependency injection."""
    from fastapi.testclient import TestClient

    from atlas.api import create_app
    from atlas.config import isolated_settings

    app = create_app(
        settings=isolated_settings(),
        store=stack.store,
        index=stack.index,
        engine=stack.engine,
        content=stack.content,
    )
    yield TestClient(app)
