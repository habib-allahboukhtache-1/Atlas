"""Cloudflare Workers AI adapters for embeddings and reranking (ADR 030).

Lets the API serve all 7 search modes inside a 512 MB free container
(Railway Free / Render Free) without installing PyTorch or loading
local models. Stdlib HTTP only (zero new dependencies).

Both adapters talk to the documented Workers AI REST endpoint:
``POST {base_url}/client/v4/accounts/{account_id}/ai/run/{model}``

Response schemas verified against Cloudflare's published JSON schemas:
- ``@cf/baai/bge-small-en-v1.5``: ``{"result": {"shape": [N, D], "data": [[...]]}}``
- ``@cf/baai/bge-reranker-base``: ``{"result": {"response": [{"id": i, "score": s}]}}``

The API token is NEVER included in error messages or logs.
"""

from __future__ import annotations

import json
import math
import urllib.error
import urllib.request
from typing import Any

from atlas.embeddings.service import EmbeddingMetadata, embedding_version

__all__ = ["CloudflareEmbedder", "CloudflareReranker"]

DEFAULT_BASE_URL = "https://api.cloudflare.com"


def _post_json(
    *,
    base_url: str,
    account_id: str,
    api_token: str,
    model_name: str,
    payload: dict[str, Any],
    timeout_seconds: float,
) -> dict[str, Any]:
    """Send one authenticated POST to Workers AI; return the parsed ``result`` dict."""
    url = f"{base_url.rstrip('/')}/client/v4/accounts/{account_id}/ai/run/{model_name}"
    body = json.dumps(payload).encode("utf-8")
    request = urllib.request.Request(
        url,
        data=body,
        headers={
            "Authorization": f"Bearer {api_token}",
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        # Never echo request headers (holds the token); keep only status and short body.
        detail = error.read().decode("utf-8", errors="replace")[:300]
        raise RuntimeError(
            f"Cloudflare Workers AI HTTP {error.code} for {model_name}: {detail}"
        ) from error
    except OSError as error:
        raise RuntimeError(
            f"Cloudflare Workers AI request failed for {model_name}: "
            f"{type(error).__name__}: {error}"
        ) from error

    try:
        envelope: object = json.loads(raw)
    except ValueError as error:
        raise RuntimeError(
            f"Cloudflare Workers AI returned invalid JSON for {model_name}"
        ) from error

    if not isinstance(envelope, dict):
        raise RuntimeError(f"Cloudflare Workers AI returned non-object response for {model_name}")
    if envelope.get("success") is False:
        errors = envelope.get("errors")
        raise RuntimeError(f"Cloudflare Workers AI error for {model_name}: {errors}")
    result = envelope.get("result")
    if not isinstance(result, dict):
        raise RuntimeError(f"Cloudflare Workers AI missing 'result' object for {model_name}")
    return result


def _l2_normalize(vector: tuple[float, ...]) -> tuple[float, ...]:
    norm = math.sqrt(math.fsum(value * value for value in vector))
    if norm == 0.0:
        return vector
    return tuple(value / norm for value in vector)


class CloudflareEmbedder:
    """Remote embedder backed by Cloudflare Workers AI (satisfies ``Embedder``)."""

    def __init__(
        self,
        model_name: str,
        *,
        account_id: str,
        api_token: str,
        dim: int = 384,
        batch_size: int = 32,
        normalize: bool = True,
        query_prefix: str | None = None,
        pooling: str = "cls",
        timeout_seconds: float = 30.0,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        if not account_id.strip():
            raise ValueError("Cloudflare account_id must not be empty")
        if not api_token.strip():
            raise ValueError("Cloudflare api_token must not be empty")
        if dim <= 0:
            raise ValueError(f"dim must be positive, got {dim}")
        if batch_size <= 0:
            raise ValueError(f"batch_size must be positive, got {batch_size}")
        if pooling not in ("cls", "mean"):
            raise ValueError(f"pooling must be 'cls' or 'mean', got {pooling!r}")
        self._model_name = model_name
        self._account_id = account_id
        self._api_token = api_token
        self._dim = dim
        self._batch_size = batch_size
        self._normalize = normalize
        self._query_prefix = query_prefix
        self._pooling = pooling
        self._timeout_seconds = timeout_seconds
        self._base_url = base_url
        self._metadata = EmbeddingMetadata(
            model_name=model_name,
            dim=dim,
            version=embedding_version(model_name, dim),
        )

    @property
    def metadata(self) -> EmbeddingMetadata:
        return self._metadata

    def embed(self, texts: list[str]) -> list[tuple[float, ...]]:
        if not texts:
            return []
        vectors: list[tuple[float, ...]] = []
        for start in range(0, len(texts), self._batch_size):
            batch = texts[start : start + self._batch_size]
            result = _post_json(
                base_url=self._base_url,
                account_id=self._account_id,
                api_token=self._api_token,
                model_name=self._model_name,
                payload={"text": batch, "pooling": self._pooling},
                timeout_seconds=self._timeout_seconds,
            )
            data = result.get("data")
            if not isinstance(data, list) or len(data) != len(batch):
                raise RuntimeError(
                    f"Cloudflare Workers AI returned unexpected embedding count for "
                    f"{self._model_name} (expected {len(batch)})"
                )
            for row in data:
                if not isinstance(row, list) or len(row) != self._dim:
                    actual = len(row) if isinstance(row, list) else type(row).__name__
                    raise RuntimeError(
                        f"Cloudflare Workers AI embedding dimension mismatch for "
                        f"{self._model_name}: expected {self._dim}, got {actual}"
                    )
                vector = tuple(float(value) for value in row)
                vectors.append(_l2_normalize(vector) if self._normalize else vector)
        return vectors

    def embed_query(self, text: str) -> tuple[float, ...]:
        query_text = f"{self._query_prefix}{text}" if self._query_prefix else text
        return self.embed([query_text])[0]


class CloudflareReranker:
    """Remote cross-encoder reranker backed by Cloudflare Workers AI (satisfies ``Reranker``)."""

    def __init__(
        self,
        model_name: str,
        *,
        account_id: str,
        api_token: str,
        timeout_seconds: float = 30.0,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        if not account_id.strip():
            raise ValueError("Cloudflare account_id must not be empty")
        if not api_token.strip():
            raise ValueError("Cloudflare api_token must not be empty")
        self._model_name = model_name
        self._account_id = account_id
        self._api_token = api_token
        self._timeout_seconds = timeout_seconds
        self._base_url = base_url

    @property
    def model_name(self) -> str:
        return self._model_name

    def score(self, query: str, texts: list[str]) -> list[float]:
        if not texts:
            return []
        result = _post_json(
            base_url=self._base_url,
            account_id=self._account_id,
            api_token=self._api_token,
            model_name=self._model_name,
            payload={"query": query, "contexts": [{"text": text} for text in texts]},
            timeout_seconds=self._timeout_seconds,
        )
        items = result.get("response")
        if not isinstance(items, list):
            raise RuntimeError(
                f"Cloudflare Workers AI missing 'response' list for {self._model_name}"
            )
        scores: list[float | None] = [None] * len(texts)
        for item in items:
            if not isinstance(item, dict):
                raise RuntimeError(
                    f"Cloudflare Workers AI returned invalid rerank item for {self._model_name}"
                )
            idx = item.get("id")
            raw_score = item.get("score")
            if (
                not isinstance(idx, int)
                or isinstance(idx, bool)
                or not (0 <= idx < len(texts))
                or not isinstance(raw_score, (int, float))
                or isinstance(raw_score, bool)
            ):
                raise RuntimeError(
                    f"Cloudflare Workers AI returned invalid rerank entry for {self._model_name}"
                )
            scores[idx] = float(raw_score)
        if any(value is None for value in scores):
            raise RuntimeError(
                f"Cloudflare Workers AI returned incomplete rerank scores for {self._model_name}"
            )
        return [value for value in scores if value is not None]
