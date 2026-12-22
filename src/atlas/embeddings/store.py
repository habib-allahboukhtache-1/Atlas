"""Vector store interface + implementations (Phase 7, ADR 020).

One contract, two implementations:

- `BruteForceVectorStore`: exact in-memory cosine scan (numpy).
  The correctness baseline - small corpora, tests, and the
  reference every other implementation must match.
- `QdrantVectorStore`: qdrant-client over an embedded local path
  (tests/dev) or a server URL (Docker Compose `qdrant` service).
  One collection per embedding version; deterministic UUIDv5
  point IDs make upserts idempotent and builds resumable.

Both implement the same search semantics: exact cosine top-K
(ties by point ID ascending, mirroring the lexical engine's
deterministic ordering), metadata filters applied *inside* the
search with ADR 016 semantics (undated documents never match a
date filter; dimensions combine with AND), and optional score
thresholds. Payloads carry chunk metadata - never chunk text;
the content store owns text.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any, Protocol

import numpy as np

if TYPE_CHECKING:
    from collections.abc import Sequence
    from datetime import date

__all__ = [
    "BruteForceVectorStore",
    "ChunkPayload",
    "MetadataFilter",
    "QdrantVectorStore",
    "VectorHit",
    "VectorPoint",
    "VectorStore",
    "point_id_for",
]

# Fixed namespace for deterministic vector point IDs. Changing it
# would orphan every stored point: treat as wire format.
_POINT_NAMESPACE = uuid.UUID("7c3e2a91-5b4d-4e8f-9a2c-1d6b8e4f5a03")


def point_id_for(doc_id: uuid.UUID, chunk_index: int, embedding_version: str) -> str:
    """Deterministic point ID: same chunk + same version -> same point."""
    return str(uuid.uuid5(_POINT_NAMESPACE, f"{embedding_version}:{doc_id}:{chunk_index}"))


@dataclass(frozen=True, slots=True)
class ChunkPayload:
    """Metadata stored with every vector (never the chunk text itself)."""

    doc_id: uuid.UUID
    chunk_index: int
    heading: str | None
    start: int
    end: int
    domain: str
    published_day: int | None  # date.toordinal() or None when undated
    published_at: str | None  # ISO 8601 for display; filtering uses the ordinal
    content_kind: str
    language: str | None
    embedding_model: str
    embedding_dim: int
    embedding_version: str


@dataclass(frozen=True, slots=True)
class VectorPoint:
    """One embedded chunk ready for upsert."""

    point_id: str
    vector: tuple[float, ...]
    payload: ChunkPayload


@dataclass(frozen=True, slots=True)
class VectorHit:
    """One search result: the chunk, where it lives, how close it is."""

    point_id: str
    doc_id: uuid.UUID
    chunk_index: int
    heading: str | None
    start: int
    end: int
    score: float


@dataclass(frozen=True, slots=True)
class MetadataFilter:
    """The four ADR 016 filter dimensions over chunk payloads."""

    domain: str | None = None
    date_from: date | None = None
    date_to: date | None = None
    content_kind: str | None = None
    language: str | None = None

    @property
    def active(self) -> bool:
        return (
            self.domain is not None
            or self.date_from is not None
            or self.date_to is not None
            or self.content_kind is not None
            or self.language is not None
        )

    def matches(self, payload: ChunkPayload) -> bool:
        """ADR 016 semantics over a payload (identical to lexical filters)."""
        if self.domain is not None and payload.domain != self.domain.lower():
            return False
        if self.content_kind is not None and payload.content_kind != self.content_kind:
            return False
        if self.language is not None and payload.language != self.language:
            return False
        if self.date_from is not None or self.date_to is not None:
            if payload.published_day is None:
                return False
            if self.date_from is not None and payload.published_day < self.date_from.toordinal():
                return False
            if self.date_to is not None and payload.published_day > self.date_to.toordinal():
                return False
        return True


class VectorStore(Protocol):
    """Nearest-neighbour search over versioned chunk vectors."""

    def upsert(self, points: Sequence[VectorPoint]) -> None:
        """Insert or replace points (idempotent by point ID)."""
        ...

    def search(
        self,
        vector: Sequence[float],
        *,
        top_k: int,
        version: str,
        filters: MetadataFilter | None = None,
        score_threshold: float | None = None,
    ) -> list[VectorHit]:
        """Exact cosine top-K within one embedding version."""
        ...

    def has_point(self, point_id: str, version: str) -> bool:
        """True when the point already exists (resumable builds)."""
        ...

    def count(self, version: str) -> int:
        """Number of points stored under an embedding version."""
        ...

    def delete_document(self, doc_id: uuid.UUID, version: str) -> int:
        """Delete every chunk point of one document in one version.

        Used by incremental indexing (ADR 024): a tombstoned document
        leaves no vectors behind, and a changed document's stale chunks
        are gone before its new ones arrive.
        """
        ...

    def delete_version(self, version: str) -> None:
        """Drop one embedding version; other versions are untouched."""
        ...


def _hit(point_id: str, payload: ChunkPayload, score: float) -> VectorHit:
    return VectorHit(
        point_id=point_id,
        doc_id=payload.doc_id,
        chunk_index=payload.chunk_index,
        heading=payload.heading,
        start=payload.start,
        end=payload.end,
        score=float(score),
    )


class BruteForceVectorStore:
    """Exact in-memory cosine scan (the correctness baseline)."""

    def __init__(self) -> None:
        self._by_version: dict[str, dict[str, tuple[np.ndarray, ChunkPayload]]] = {}

    def upsert(self, points: Sequence[VectorPoint]) -> None:
        for point in points:
            version = point.payload.embedding_version
            bucket = self._by_version.setdefault(version, {})
            bucket[point.point_id] = (np.asarray(point.vector, dtype=np.float64), point.payload)

    def search(
        self,
        vector: Sequence[float],
        *,
        top_k: int,
        version: str,
        filters: MetadataFilter | None = None,
        score_threshold: float | None = None,
    ) -> list[VectorHit]:
        bucket = self._by_version.get(version)
        if not bucket or top_k <= 0:
            return []
        query = np.asarray(vector, dtype=np.float64)
        query_norm = float(np.linalg.norm(query))
        scored: list[VectorHit] = []
        for point_id, (matrix_row, payload) in bucket.items():
            if filters is not None and not filters.matches(payload):
                continue
            denom = query_norm * float(np.linalg.norm(matrix_row))
            score = 0.0 if denom == 0.0 else float(query @ matrix_row) / denom
            if score_threshold is not None and score < score_threshold:
                continue
            scored.append(_hit(point_id, payload, score))
        scored.sort(key=lambda hit: (-hit.score, hit.point_id))
        return scored[:top_k]

    def has_point(self, point_id: str, version: str) -> bool:
        return point_id in self._by_version.get(version, {})

    def count(self, version: str) -> int:
        return len(self._by_version.get(version, {}))

    def delete_document(self, doc_id: uuid.UUID, version: str) -> int:
        bucket = self._by_version.get(version, {})
        doomed = [pid for pid, (_v, payload) in bucket.items() if payload.doc_id == doc_id]
        for pid in doomed:
            del bucket[pid]
        return len(doomed)

    def delete_version(self, version: str) -> None:
        self._by_version.pop(version, None)


class QdrantVectorStore:
    """Qdrant-backed store (embedded local path or server URL).

    Collections are per embedding version; searches run with
    `exact=True` so results match the brute-force baseline
    bit-for-bit at Phase 7 scale (ADR 020).
    """

    def __init__(
        self,
        *,
        path: str | None = None,
        url: str | None = None,
        api_key: str | None = None,
        collection_prefix: str = "atlas-chunks",
    ) -> None:
        try:
            from qdrant_client import QdrantClient
        except ImportError as error:
            raise RuntimeError(
                "qdrant-client is not installed; "
                "install the semantic extra: pip install '.[semantic]'"
            ) from error
        self._prefix = collection_prefix
        # Local/embedded mode is exact by construction and rejects search
        # params; only a server connection gets explicit exact=True (ADR 020).
        self._server_mode = url is not None
        if url is not None:
            self._client = QdrantClient(url=url, api_key=api_key)
        elif path is not None:
            self._client = QdrantClient(path=path)
        else:
            self._client = QdrantClient(":memory:")

    def _collection(self, version: str) -> str:
        return f"{self._prefix}-{version}"

    def _ensure_collection(self, version: str, dim: int) -> None:
        from qdrant_client import models

        name = self._collection(version)
        existing = {collection.name for collection in self._client.get_collections().collections}
        if name not in existing:
            self._client.create_collection(
                collection_name=name,
                vectors_config=models.VectorParams(size=dim, distance=models.Distance.COSINE),
            )

    def upsert(self, points: Sequence[VectorPoint]) -> None:
        from qdrant_client import models

        if not points:
            return
        by_version: dict[str, list[VectorPoint]] = {}
        for point in points:
            by_version.setdefault(point.payload.embedding_version, []).append(point)
        for version, group in by_version.items():
            self._ensure_collection(version, len(group[0].vector))
            self._client.upsert(
                collection_name=self._collection(version),
                points=[
                    models.PointStruct(
                        id=point.point_id,
                        vector=list(point.vector),
                        payload=_payload_dict(point.payload),
                    )
                    for point in group
                ],
            )

    def search(
        self,
        vector: Sequence[float],
        *,
        top_k: int,
        version: str,
        filters: MetadataFilter | None = None,
        score_threshold: float | None = None,
    ) -> list[VectorHit]:
        from qdrant_client import models

        name = self._collection(version)
        existing = {c.name for c in self._client.get_collections().collections}
        if name not in existing or top_k <= 0:
            return []
        query_filter = _qdrant_filter(filters) if filters is not None and filters.active else None
        kwargs: dict[str, Any] = {
            "collection_name": name,
            "query": list(vector),
            "query_filter": query_filter,
            "limit": top_k,
            "score_threshold": score_threshold,
            "with_payload": True,
        }
        if self._server_mode:
            # Exact search on the server (ADR 020); local mode is exact
            # already and rejects the parameter outright.
            kwargs["params"] = models.SearchParams(exact=True)
        result = self._client.query_points(**kwargs)
        hits: list[VectorHit] = []
        for point in result.points:
            payload = _payload_from_dict(point.payload)
            hits.append(_hit(str(point.id), payload, float(point.score)))
        # query_points already orders by score desc; re-sort with the
        # shared tie-break so both implementations agree exactly.
        hits.sort(key=lambda hit: (-hit.score, hit.point_id))
        return hits

    def has_point(self, point_id: str, version: str) -> bool:
        name = self._collection(version)
        existing = {c.name for c in self._client.get_collections().collections}
        if name not in existing:
            return False
        found = self._client.retrieve(collection_name=name, ids=[point_id], with_payload=False)
        return len(found) > 0

    def count(self, version: str) -> int:
        name = self._collection(version)
        existing = {c.name for c in self._client.get_collections().collections}
        if name not in existing:
            return 0
        return int(self._client.count(collection_name=name, exact=True).count)

    def delete_document(self, doc_id: uuid.UUID, version: str) -> int:
        from qdrant_client import models

        name = self._collection(version)
        existing = {c.name for c in self._client.get_collections().collections}
        if name not in existing:
            return 0
        before = int(self._client.count(collection_name=name, exact=True).count)
        self._client.delete(
            collection_name=name,
            points_selector=models.FilterSelector(
                filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="doc_id", match=models.MatchValue(value=str(doc_id))
                        )
                    ]
                )
            ),
        )
        after = int(self._client.count(collection_name=name, exact=True).count)
        return before - after

    def delete_version(self, version: str) -> None:
        name = self._collection(version)
        existing = {c.name for c in self._client.get_collections().collections}
        if name in existing:
            self._client.delete_collection(collection_name=name)


def _payload_dict(payload: ChunkPayload) -> dict[str, object]:
    return {
        "doc_id": str(payload.doc_id),
        "chunk_index": payload.chunk_index,
        "heading": payload.heading,
        "start": payload.start,
        "end": payload.end,
        "domain": payload.domain,
        "published_day": payload.published_day,
        "published_at": payload.published_at,
        "content_kind": payload.content_kind,
        "language": payload.language,
        "embedding_model": payload.embedding_model,
        "embedding_dim": payload.embedding_dim,
        "embedding_version": payload.embedding_version,
    }


def _as_int(value: object) -> int:
    assert isinstance(value, int) and not isinstance(value, bool)
    return value


def _as_str(value: object) -> str:
    assert isinstance(value, str)
    return value


def _opt_int(value: object) -> int | None:
    return None if value is None else _as_int(value)


def _opt_str(value: object) -> str | None:
    return None if value is None else _as_str(value)


def _payload_from_dict(raw: dict[str, object] | None) -> ChunkPayload:
    assert raw is not None
    return ChunkPayload(
        doc_id=uuid.UUID(_as_str(raw["doc_id"])),
        chunk_index=_as_int(raw["chunk_index"]),
        heading=_opt_str(raw.get("heading")),
        start=_as_int(raw["start"]),
        end=_as_int(raw["end"]),
        domain=_as_str(raw["domain"]),
        published_day=_opt_int(raw.get("published_day")),
        published_at=_opt_str(raw.get("published_at")),
        content_kind=_as_str(raw["content_kind"]),
        language=_opt_str(raw.get("language")),
        embedding_model=_as_str(raw["embedding_model"]),
        embedding_dim=_as_int(raw["embedding_dim"]),
        embedding_version=_as_str(raw["embedding_version"]),
    )


def _qdrant_filter(filters: MetadataFilter) -> Any:
    from qdrant_client import models

    conditions: list[Any] = []
    if filters.domain is not None:
        conditions.append(
            models.FieldCondition(
                key="domain", match=models.MatchValue(value=filters.domain.lower())
            )
        )
    if filters.content_kind is not None:
        conditions.append(
            models.FieldCondition(
                key="content_kind", match=models.MatchValue(value=filters.content_kind)
            )
        )
    if filters.language is not None:
        conditions.append(
            models.FieldCondition(key="language", match=models.MatchValue(value=filters.language))
        )
    range_conditions: dict[str, int] = {}
    if filters.date_from is not None:
        range_conditions["gte"] = filters.date_from.toordinal()
    if filters.date_to is not None:
        range_conditions["lte"] = filters.date_to.toordinal()
    if range_conditions:
        conditions.append(
            models.FieldCondition(key="published_day", range=models.Range(**range_conditions))
        )
    return models.Filter(must=conditions)
