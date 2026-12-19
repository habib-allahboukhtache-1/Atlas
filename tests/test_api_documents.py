"""Contract tests for the A5 document endpoints.

Runs against the real fixture stack (28 astronomy/volcano docs). The
assertions are structural invariants plus values recomputed
independently from the store and the token sidecar - never copied from
the implementation's own output.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from atlas.analysis.analyzer import query_analyzer

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

    from tests.evaluation_support import FixtureStack

ANALYZER = query_analyzer()
DOC_URL = "/api/v1/documents"


def _first_doc_id(client: TestClient, query: str = "telescope") -> str:
    body = client.get("/api/v1/search", params={"query": query, "page_size": 3}).json()
    assert body["results"], f"fixture corpus should match {query!r}"
    return str(body["results"][0]["doc_id"])


# --- GET /documents/{id} ----------------------------------------------------------------


def test_document_returns_real_metadata_and_body(client: TestClient, stack: FixtureStack) -> None:
    doc_id = _first_doc_id(client)
    body = client.get(f"{DOC_URL}/{doc_id}")
    assert body.status_code == 200
    doc = body.json()

    # Every metadata field is the store row's, unchanged.
    assert stack.store is not None
    row = stack.store.get(uuid.UUID(doc_id))
    assert row is not None
    assert doc["id"] == doc_id
    assert doc["canonical_source"] == row.canonical_source
    assert doc["title"] == row.title
    assert doc["source_system"] == row.source_system
    assert doc["content_kind"] == row.content_kind.value
    assert doc["content_hash"] == row.content_hash
    assert doc["extraction_status"] == row.extraction_status.value
    # The row's timestamp, round-tripped through JSON (serialization
    # form aside, e.g. the "Z" suffix Pydantic emits for UTC).
    assert datetime.fromisoformat(doc["created_at"]) == row.created_at

    # The body is the cleaned text from disk, not the store's empty placeholder.
    assert doc["body"] is not None and doc["body"], "fixture docs carry cleaned content"
    assert isinstance(doc["headings"], list)


def test_document_unknown_id_is_a_stable_404(client: TestClient) -> None:
    missing = str(uuid.uuid4())
    body = client.get(f"{DOC_URL}/{missing}")
    assert body.status_code == 404
    assert body.json()["code"] == "not_found"
    assert missing in body.json()["detail"]


def test_document_malformed_id_is_a_stable_404(client: TestClient) -> None:
    body = client.get(f"{DOC_URL}/not-a-uuid")
    assert body.status_code == 404
    assert body.json()["code"] == "not_found"


def test_document_missing_content_is_an_honest_null(
    client: TestClient, stack: FixtureStack
) -> None:
    # The metadata row exists but the content files do not: the metadata
    # is real, the content is null - never fabricated, never a 500.
    doc_id = _first_doc_id(client)
    assert stack.content is not None
    cleaned = stack.content.root / "cleaned"
    (cleaned / f"{doc_id}.txt").unlink()
    (cleaned / f"{doc_id}.json").unlink()

    body = client.get(f"{DOC_URL}/{doc_id}")
    assert body.status_code == 200
    doc = body.json()
    assert doc["body"] is None
    assert doc["headings"] == []
    assert doc["title"] is not None, "metadata still renders"


# --- GET /documents/{id}/similar ----------------------------------------------------------


def test_similar_is_lexical_and_excludes_the_source(
    client: TestClient,
) -> None:
    doc_id = _first_doc_id(client)
    body = client.get(f"{DOC_URL}/{doc_id}/similar")
    assert body.status_code == 200
    sim = body.json()

    assert sim["lexical"] is True, "the endpoint can only ever claim lexical similarity"
    assert sim["terms"], "a fixture doc has analyzable content"
    assert sim["query"] == " OR ".join(sim["terms"])
    assert sim["results"], "the fixture corpus has look-alikes for telescope docs"
    assert all(item["doc_id"] != doc_id for item in sim["results"]), "self excluded"


def test_similar_terms_are_recomputed_from_the_token_sidecar(
    client: TestClient, stack: FixtureStack
) -> None:
    # The contract, recomputed independently: top similar_max_terms index
    # terms by (-frequency, term) over the analyzed token stream.
    doc_id = _first_doc_id(client)
    assert stack.content is not None
    counts: dict[str, int] = {}
    for token in stack.content.load_tokens(uuid.UUID(doc_id)):
        counts[token.text] = counts.get(token.text, 0) + 1
    expected = [text for text, _count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))[:8]]
    sim = client.get(f"{DOC_URL}/{doc_id}/similar").json()
    assert sim["terms"] == expected


def test_similar_snippets_highlight_only_query_terms(client: TestClient) -> None:
    doc_id = _first_doc_id(client)
    sim = client.get(f"{DOC_URL}/{doc_id}/similar").json()
    stems = frozenset(sim["terms"])
    for item in sim["results"]:
        snippet = item["snippet"]
        assert snippet is not None, "fixture docs carry cleaned bodies"
        for highlight in snippet["highlights"]:
            word = snippet["text"][highlight["start"] : highlight["end"]]
            resolved = {token.text for token in ANALYZER.analyze(word)}
            assert resolved, "highlighted words analyze to something"
            assert resolved <= stems, f"{word!r} is not a query term"


def test_similar_respects_the_limit(client: TestClient) -> None:
    doc_id = _first_doc_id(client)
    sim = client.get(f"{DOC_URL}/{doc_id}/similar", params={"limit": 3}).json()
    assert len(sim["results"]) <= 3


def test_similar_is_deterministic_apart_from_latency(client: TestClient) -> None:
    doc_id = _first_doc_id(client)
    first = client.get(f"{DOC_URL}/{doc_id}/similar").json()
    second = client.get(f"{DOC_URL}/{doc_id}/similar").json()
    # took_ms is measured per request by design; everything else is pure.
    first.pop("took_ms")
    second.pop("took_ms")
    assert first == second


def test_similar_survives_missing_body_but_intact_sidecar(
    client: TestClient, stack: FixtureStack
) -> None:
    # The token sidecar drives term selection; the cleaned body drives
    # snippets. The source keeps its sidecar (its terms stay real even
    # with no body), and a *result* document loses its body - so the
    # honest-null snippet path is observable in the response.
    doc_id = _first_doc_id(client)
    assert stack.content is not None
    cleaned = stack.content.root / "cleaned"
    for suffix in (".txt", ".json"):
        (cleaned / f"{doc_id}{suffix}").unlink()

    sim = client.get(f"{DOC_URL}/{doc_id}/similar")
    assert sim.status_code == 200
    body = sim.json()
    assert body["terms"], "the sidecar still yields real terms"
    assert all(item["doc_id"] != doc_id for item in body["results"])

    victim = str(body["results"][0]["doc_id"])
    (cleaned / f"{victim}.txt").unlink()
    (cleaned / f"{victim}.json").unlink()
    after = client.get(f"{DOC_URL}/{doc_id}/similar").json()
    by_id = {item["doc_id"]: item["snippet"] for item in after["results"]}
    assert by_id[victim] is None, "the body-less result is honestly null"
    assert any(snippet is not None for snippet in by_id.values()), "others still render"


def test_similar_without_any_content_is_an_honest_empty(
    client: TestClient, stack: FixtureStack
) -> None:
    # Row exists, all content gone: an empty list with an empty query -
    # never an error, never a fabricated query.
    doc_id = _first_doc_id(client)
    assert stack.content is not None
    cleaned = stack.content.root / "cleaned"
    for suffix in (".txt", ".json", ".tokens.json"):
        (cleaned / f"{doc_id}{suffix}").unlink()

    sim = client.get(f"{DOC_URL}/{doc_id}/similar")
    assert sim.status_code == 200
    body = sim.json()
    assert body["terms"] == []
    assert body["query"] == ""
    assert body["results"] == []
    assert body["lexical"] is True


def test_similar_unknown_id_is_a_stable_404(client: TestClient) -> None:
    missing = str(uuid.uuid4())
    body = client.get(f"{DOC_URL}/{missing}/similar")
    assert body.status_code == 404
    assert body.json()["code"] == "not_found"


# --- OpenAPI contract ---------------------------------------------------------------------


def test_document_routes_are_in_the_openapi_schema(client: TestClient) -> None:
    schema: dict[str, Any] = client.get("/openapi.json").json()
    assert f"{DOC_URL}/{{doc_id}}" in schema["paths"]
    assert f"{DOC_URL}/{{doc_id}}/similar" in schema["paths"]
