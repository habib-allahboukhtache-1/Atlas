"""Embedding service tests (Phase 7, ADR 019): the hashing fake only.

The real Sentence Transformers embedder is covered by exactly one
env-gated integration test (test_embeddings_integration.py); unit
tests never download a model.
"""

from __future__ import annotations

import importlib.util
import math

import pytest

from atlas.config import EmbeddingConfig, SemanticSettings
from atlas.embeddings.service import (
    HashingEmbedder,
    SentenceTransformersEmbedder,
    cosine,
    embedding_version,
)


def test_hashing_embedder_is_deterministic() -> None:
    embedder = HashingEmbedder(dim=32)
    first = embedder.embed(["telescope survey galaxy", "radio telescope array"])
    second = embedder.embed(["telescope survey galaxy", "radio telescope array"])
    assert first == second


def test_metadata_and_version() -> None:
    embedder = HashingEmbedder(dim=48)
    meta = embedder.metadata
    assert meta.model_name == "hashing-fake"
    assert meta.dim == 48
    assert meta.version == embedding_version("hashing-fake", 48)
    assert embedding_version("model-a", 384) != embedding_version("model-b", 384)
    assert embedding_version("model-a", 384) != embedding_version("model-a", 768)


def test_vectors_are_unit_norm_and_batch_order_preserved() -> None:
    embedder = HashingEmbedder(dim=64)
    texts = ["alpha beta", "gamma delta epsilon", ""]
    vectors = embedder.embed(texts)
    assert len(vectors) == len(texts)
    for vector in vectors[:2]:
        assert len(vector) == 64
        norm = math.sqrt(math.fsum(v * v for v in vector))
        assert norm == pytest.approx(1.0)
    # Empty text -> zero vector (honest, no fake direction).
    assert vectors[2] == tuple(0.0 for _ in range(64))


def test_empty_batch() -> None:
    assert HashingEmbedder().embed([]) == []


def test_shared_vocabulary_is_more_similar() -> None:
    embedder = HashingEmbedder(dim=128)
    query = embedder.embed_query("telescope observatory survey")
    related = embedder.embed_query("survey telescope")
    unrelated = embedder.embed_query("banana bread baking recipe")
    assert cosine(query, related) > cosine(query, unrelated)
    assert cosine(query, related) > 0.3


def test_cosine_zero_vector_is_zero() -> None:
    assert cosine((0.0, 0.0), (1.0, 0.0)) == 0.0
    assert cosine((1.0, 0.0), (0.0, 1.0)) == 0.0


def test_invalid_dim_rejected() -> None:
    with pytest.raises(ValueError, match="dim"):
        HashingEmbedder(dim=0)


def test_embed_query_matches_embed() -> None:
    embedder = HashingEmbedder(dim=16)
    assert embedder.embed_query("some query") == embedder.embed(["some query"])[0]


def test_semantic_settings_defaults_are_cpu_sized() -> None:
    settings = SemanticSettings()
    assert settings.embedding.device == "cpu"
    assert settings.embedding.normalize is True
    assert settings.vector.backend == "memory"
    assert settings.fusion.rrf_k == 60
    assert settings.rerank.top_n == 20
    # Config is env-overridable per ADR 003 (values shown, not parsed here).
    custom = EmbeddingConfig(model_name="org/other-model", batch_size=8)
    assert custom.model_name == "org/other-model"


@pytest.mark.skipif(
    importlib.util.find_spec("sentence_transformers") is not None,
    reason="only tested where the semantic extra is absent",
)
def test_st_embedder_without_library_is_a_clear_error() -> None:
    with pytest.raises(RuntimeError, match=r"sentence-transformers is not installed"):
        SentenceTransformersEmbedder("whatever/model")
