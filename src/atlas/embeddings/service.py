"""Embedding service behind an interface (Phase 7, ADR 019).

`Embedder` is the protocol every implementation satisfies:
deterministic `embed` for passages, `embed_query` for search text
(some models want an instruction prefix on queries only), and
self-describing metadata (model name, dimension, version) that
travels with every stored vector so old and new embedding
versions can coexist.

Two implementations ship:

- `HashingEmbedder` - a bag-of-words hashing fake: deterministic,
  dependency-free, and semantically crude in exactly the right
  way for tests (texts sharing words get similar vectors). Unit
  tests use this exclusively; models are never downloaded in tests.
- `SentenceTransformersEmbedder` - the real thing, lazily
  imported (the `semantic` extra), batched, CPU by default.
  Import failure is a clear runtime error, not a crash at import
  time of the whole application.
"""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass
from typing import Protocol

__all__ = [
    "Embedder",
    "EmbeddingMetadata",
    "HashingEmbedder",
    "SentenceTransformersEmbedder",
    "cosine",
    "embedding_version",
]

_WORD = re.compile(r"[a-z0-9]+")


@dataclass(frozen=True, slots=True)
class EmbeddingMetadata:
    """What produced a set of vectors - stored with every vector."""

    model_name: str
    dim: int
    version: str


def embedding_version(model_name: str, dim: int) -> str:
    """Stable version string for a (model, dim) pair.

    Regenerating under a new model yields a new version; the old
    vectors stay addressable under theirs (ADR 020 collections).
    """
    digest = hashlib.sha256(f"{model_name}@{dim}".encode()).hexdigest()[:8]
    slug = re.sub(r"[^a-z0-9]+", "-", model_name.lower()).strip("-")
    return f"{slug}-{dim}-{digest}"


def cosine(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """Cosine similarity; 0.0 when either vector is zero-length."""
    dot = math.fsum(x * y for x, y in zip(a, b, strict=True))
    norm_a = math.sqrt(math.fsum(x * x for x in a))
    norm_b = math.sqrt(math.fsum(y * y for y in b))
    if norm_a == 0.0 or norm_b == 0.0:
        return 0.0
    return dot / (norm_a * norm_b)


class Embedder(Protocol):
    """The embedding boundary: passages in, vectors out, metadata attached."""

    @property
    def metadata(self) -> EmbeddingMetadata: ...

    def embed(self, texts: list[str]) -> list[tuple[float, ...]]:
        """Embed passages, preserving input order."""
        ...

    def embed_query(self, text: str) -> tuple[float, ...]:
        """Embed one search query (model-specific prefixes allowed)."""
        ...


class HashingEmbedder:
    """Deterministic bag-of-words hashing embedder (the test fake).

    Each token votes into a hashed bucket with a hashed sign;
    the sum is L2-normalized. Texts sharing vocabulary land near
    each other, disjoint texts stay near-orthogonal - enough
    semantic structure for aggregation/fusion tests without any
    model download. NOT a retrieval-quality embedder.
    """

    def __init__(self, dim: int = 64) -> None:
        if dim <= 0:
            raise ValueError(f"dim must be positive, got {dim}")
        self._dim = dim
        self._metadata = EmbeddingMetadata(
            model_name="hashing-fake",
            dim=dim,
            version=embedding_version("hashing-fake", dim),
        )

    @property
    def metadata(self) -> EmbeddingMetadata:
        return self._metadata

    def embed(self, texts: list[str]) -> list[tuple[float, ...]]:
        return [self._embed_one(text) for text in texts]

    def embed_query(self, text: str) -> tuple[float, ...]:
        return self._embed_one(text)

    def _embed_one(self, text: str) -> tuple[float, ...]:
        vector = [0.0] * self._dim
        for token in _WORD.findall(text.lower()):
            digest = hashlib.sha256(token.encode()).digest()
            bucket = int.from_bytes(digest[:4], "big") % self._dim
            vector[bucket] += 1.0 if digest[4] % 2 == 0 else -1.0
        norm = math.sqrt(math.fsum(value * value for value in vector))
        if norm == 0.0:
            return tuple(vector)
        return tuple(value / norm for value in vector)


class SentenceTransformersEmbedder:
    """Real embedder via the `semantic` extra (lazy import).

    Construction downloads/loads the configured open-source model
    (cached by Hugging Face afterwards). This is the ONLY code
    path allowed to touch the network for models, and unit tests
    never construct it (one env-gated integration test does).
    """

    def __init__(
        self,
        model_name: str,
        *,
        batch_size: int = 32,
        device: str = "cpu",
        normalize: bool = True,
        query_prefix: str | None = None,
    ) -> None:
        try:
            from sentence_transformers import SentenceTransformer
        except ImportError as error:
            raise RuntimeError(
                "sentence-transformers is not installed; "
                "install the semantic extra: pip install '.[semantic]'"
            ) from error
        self._batch_size = batch_size
        self._normalize = normalize
        self._query_prefix = query_prefix
        self._model = SentenceTransformer(model_name, device=device)
        dim = self._detect_dim()
        self._metadata = EmbeddingMetadata(
            model_name=model_name,
            dim=dim,
            version=embedding_version(model_name, dim),
        )

    def _detect_dim(self) -> int:
        # The getter was renamed in sentence-transformers 6; try the new
        # name first so we never trigger its deprecation warning.
        for attr in ("get_embedding_dimension", "get_sentence_embedding_dimension"):
            getter = getattr(self._model, attr, None)
            if callable(getter):
                return int(getter())
        encoded = self._model.encode(["probe"], show_progress_bar=False)
        return len(encoded[0])

    @property
    def metadata(self) -> EmbeddingMetadata:
        return self._metadata

    def embed(self, texts: list[str]) -> list[tuple[float, ...]]:
        if not texts:
            return []
        encoded = self._model.encode(
            list(texts),
            batch_size=self._batch_size,
            normalize_embeddings=self._normalize,
            show_progress_bar=False,
        )
        return [tuple(float(value) for value in row) for row in encoded]

    def embed_query(self, text: str) -> tuple[float, ...]:
        query_text = f"{self._query_prefix}{text}" if self._query_prefix else text
        return self.embed([query_text])[0]
