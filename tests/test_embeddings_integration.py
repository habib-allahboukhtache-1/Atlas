"""SLOW integration test with the real embedding model (ADR 019).

Skipped unless ATLAS_SEMANTIC_INTEGRATION=1. This is the single
test allowed to download a model; every other test uses the
hashing fake. Run explicitly before a release:

    $env:ATLAS_SEMANTIC_INTEGRATION=1; pytest tests/test_embeddings_integration.py
"""

from __future__ import annotations

import math
import os

import pytest

from atlas.config import SemanticSettings
from atlas.embeddings.service import SentenceTransformersEmbedder, cosine

pytestmark = [
    pytest.mark.semantic_integration,
    pytest.mark.skipif(
        os.environ.get("ATLAS_SEMANTIC_INTEGRATION") != "1",
        reason="slow real-model test: set ATLAS_SEMANTIC_INTEGRATION=1",
    ),
]


@pytest.fixture(scope="module")
def real_embedder() -> SentenceTransformersEmbedder:
    pytest.importorskip("sentence_transformers")
    config = SemanticSettings().embedding
    return SentenceTransformersEmbedder(
        config.model_name,
        batch_size=config.batch_size,
        device=config.device,
        normalize=config.normalize,
        query_prefix=config.query_prefix,
    )


def test_real_model_embeds_and_ranks_sensibly(
    real_embedder: SentenceTransformersEmbedder,
) -> None:
    meta = real_embedder.metadata
    assert meta.dim > 0
    assert meta.model_name

    telescope = real_embedder.embed_query("telescope observatory survey galaxy")
    related = real_embedder.embed(["galaxy survey using a large telescope"])[0]
    unrelated = real_embedder.embed(["banana bread baking recipe with walnuts"])[0]

    assert len(telescope) == meta.dim
    norm = math.sqrt(math.fsum(v * v for v in telescope))
    assert norm == pytest.approx(1.0, abs=0.01)  # normalize=True default
    assert cosine(telescope, related) > cosine(telescope, unrelated)
