"""Cloudflare Workers AI adapters (Phase 11 addendum, ADR 030).

No network and no real token: ``urllib.request.urlopen`` is stubbed with
canned Workers AI envelopes (shapes verified against Cloudflare's
published JSON schemas). The tests also pin the security contract: the
API token never appears in any error message.
"""

from __future__ import annotations

import email.message
import io
import json
import math
import urllib.error
import urllib.request
from typing import Any

import pytest

from atlas.embeddings.cloudflare import CloudflareEmbedder, CloudflareReranker

TOKEN = "cf-secret-token-value"
EMBED_MODEL = "@cf/baai/bge-small-en-v1.5"
RERANK_MODEL = "@cf/baai/bge-reranker-base"


class _FakeResponse(io.BytesIO):
    """Minimal context-manager response for urlopen stubs."""

    def __enter__(self) -> _FakeResponse:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


def _stub_urlopen(monkeypatch: pytest.MonkeyPatch, handler: Any) -> list[dict[str, Any]]:
    """Replace urlopen; records each request's parsed JSON body."""
    bodies: list[dict[str, Any]] = []

    def fake_urlopen(request: Any, timeout: float = 0) -> Any:
        assert request.headers.get("Authorization") == f"Bearer {TOKEN}"
        bodies.append(json.loads(request.data.decode()))
        return _FakeResponse(json.dumps(handler(request, bodies[-1])).encode())

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)
    return bodies


@pytest.fixture()
def embedder() -> CloudflareEmbedder:
    return CloudflareEmbedder(EMBED_MODEL, account_id="acc-1", api_token=TOKEN, dim=3, batch_size=2)


def test_embed_normalizes_batches_and_preserves_order(
    monkeypatch: pytest.MonkeyPatch, embedder: CloudflareEmbedder
) -> None:
    def handler(_request: Any, body: dict[str, Any]) -> dict[str, Any]:
        rows = [[float(i + 1)] * 3 for i in range(len(body["text"]))]
        return {
            "success": True,
            "result": {"shape": [len(rows), 3], "data": rows, "pooling": "cls"},
        }

    bodies = _stub_urlopen(monkeypatch, handler)
    vectors = embedder.embed(["a", "b", "c"])
    assert len(bodies) == 2  # batch_size=2 -> two requests
    assert bodies[0]["pooling"] == "cls"
    assert len(vectors) == 3
    for vector in vectors:
        assert math.sqrt(math.fsum(v * v for v in vector)) == pytest.approx(1.0)
    assert embedder.metadata.model_name == EMBED_MODEL
    assert embedder.metadata.dim == 3
    assert embedder.embed([]) == []


def test_embed_query_applies_prefix(monkeypatch: pytest.MonkeyPatch) -> None:
    embedder = CloudflareEmbedder(
        EMBED_MODEL, account_id="acc-1", api_token=TOKEN, dim=2, query_prefix="Q: "
    )

    def handler(_request: Any, _body: dict[str, Any]) -> dict[str, Any]:
        return {"success": True, "result": {"data": [[3.0, 4.0]], "pooling": "cls"}}

    bodies = _stub_urlopen(monkeypatch, handler)
    vector = embedder.embed_query("telescope")
    assert bodies[0]["text"] == ["Q: telescope"]
    assert vector == pytest.approx((0.6, 0.8))


def test_embed_dimension_mismatch_is_a_clear_error(
    monkeypatch: pytest.MonkeyPatch, embedder: CloudflareEmbedder
) -> None:
    def handler(_request: Any, _body: dict[str, Any]) -> dict[str, Any]:
        return {"success": True, "result": {"data": [[1.0, 2.0]], "pooling": "cls"}}

    _stub_urlopen(monkeypatch, handler)
    with pytest.raises(RuntimeError, match="dimension mismatch"):
        embedder.embed(["one text"])


def test_embed_failure_envelope_is_a_clear_error(
    monkeypatch: pytest.MonkeyPatch, embedder: CloudflareEmbedder
) -> None:
    def handler(_request: Any, _body: dict[str, Any]) -> dict[str, Any]:
        return {"success": False, "errors": [{"message": "model not found"}]}

    _stub_urlopen(monkeypatch, handler)
    with pytest.raises(RuntimeError, match="model not found"):
        embedder.embed(["x"])


def test_token_never_leaks_into_errors(
    monkeypatch: pytest.MonkeyPatch, embedder: CloudflareEmbedder
) -> None:
    def boom(*_args: Any, **_kwargs: Any) -> Any:
        raise urllib.error.HTTPError(
            "https://api.cloudflare.com/x",
            401,
            "Unauthorized",
            email.message.Message(),
            io.BytesIO(b'{"errors":[]}'),
        )

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    with pytest.raises(RuntimeError) as excinfo:
        embedder.embed(["x"])
    assert TOKEN not in str(excinfo.value)


def test_rerank_maps_scores_back_to_input_order(monkeypatch: pytest.MonkeyPatch) -> None:
    reranker = CloudflareReranker(RERANK_MODEL, account_id="acc-1", api_token=TOKEN)

    def handler(_request: Any, body: dict[str, Any]) -> dict[str, Any]:
        assert body["query"] == "telescope"
        # Out of order on purpose: the adapter must place by id.
        return {
            "success": True,
            "result": {"response": [{"id": 1, "score": 0.9}, {"id": 0, "score": 0.3}]},
        }

    _stub_urlopen(monkeypatch, handler)
    assert reranker.score("telescope", ["radio array", "optical telescope"]) == [0.3, 0.9]
    assert reranker.score("telescope", []) == []
    assert reranker.model_name == RERANK_MODEL


def test_rerank_incomplete_scores_is_a_clear_error(monkeypatch: pytest.MonkeyPatch) -> None:
    reranker = CloudflareReranker(RERANK_MODEL, account_id="acc-1", api_token=TOKEN)

    def handler(_request: Any, _body: dict[str, Any]) -> dict[str, Any]:
        return {"success": True, "result": {"response": [{"id": 0, "score": 0.5}]}}

    _stub_urlopen(monkeypatch, handler)
    with pytest.raises(RuntimeError, match="incomplete rerank scores"):
        reranker.score("q", ["a", "b"])


def test_construction_rejects_empty_credentials() -> None:
    with pytest.raises(ValueError, match="api_token"):
        CloudflareEmbedder(EMBED_MODEL, account_id="acc-1", api_token=" ")
    with pytest.raises(ValueError, match="account_id"):
        CloudflareReranker(RERANK_MODEL, account_id="", api_token=TOKEN)
