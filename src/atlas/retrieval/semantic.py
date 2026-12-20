"""Semantic retrieval: query embedding -> top chunks -> documents.

The aggregation choice (ADR 021): a document's semantic score is
its best chunk's cosine (max-pooling); ties inside a document go
to the smallest chunk index; documents sort by `(score desc,
doc UUID asc)`. The best chunk is returned alongside so callers
can use it as the snippet (its offsets slice the exact source
text, ADR 018).

Query embeddings are cached per context (the evaluation runner
repeats each query for latency measurement; re-embedding the same
text would measure the encoder cache, not retrieval).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import uuid
    from collections.abc import Sequence

    from atlas.embeddings.service import Embedder
    from atlas.embeddings.store import MetadataFilter, VectorHit, VectorStore

__all__ = ["SemanticContext", "SemanticDocResult", "aggregate_hits", "semantic_search"]


@dataclass(slots=True)
class SemanticContext:
    """Everything semantic retrieval needs, built once per process."""

    embedder: Embedder
    store: VectorStore
    query_cache: dict[str, tuple[float, ...]] = field(default_factory=dict)

    @property
    def version(self) -> str:
        return self.embedder.metadata.version

    def embed_query_cached(self, text: str) -> tuple[float, ...]:
        cached = self.query_cache.get(text)
        if cached is None:
            cached = self.embedder.embed_query(text)
            self.query_cache[text] = cached
        return cached


@dataclass(frozen=True, slots=True)
class SemanticDocResult:
    """One document-level semantic hit: best chunk + its cosine."""

    doc: uuid.UUID
    score: float
    best: VectorHit


def aggregate_hits(hits: Sequence[VectorHit]) -> list[SemanticDocResult]:
    """Best chunk per document (max cosine; tie -> smallest chunk index)."""
    best: dict[uuid.UUID, VectorHit] = {}
    for hit in hits:
        current = best.get(hit.doc_id)
        if (
            current is None
            or hit.score > current.score
            or (hit.score == current.score and hit.chunk_index < current.chunk_index)
        ):
            best[hit.doc_id] = hit
    results = [
        SemanticDocResult(doc=hit.doc_id, score=hit.score, best=hit) for hit in best.values()
    ]
    results.sort(key=lambda result: (-result.score, result.doc))
    return results


def semantic_search(
    context: SemanticContext,
    query_text: str,
    *,
    top_chunks: int,
    filters: MetadataFilter | None = None,
    score_threshold: float | None = None,
) -> list[SemanticDocResult]:
    """Embed the query, fetch top chunks, aggregate to documents."""
    if top_chunks <= 0:
        raise ValueError(f"top_chunks must be positive, got {top_chunks}")
    vector = context.embed_query_cached(query_text)
    hits = context.store.search(
        vector,
        top_k=top_chunks,
        version=context.version,
        filters=filters,
        score_threshold=score_threshold,
    )
    return aggregate_hits(hits)
