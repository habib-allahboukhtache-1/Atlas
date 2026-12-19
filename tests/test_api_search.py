"""Contract tests for GET/POST /api/v1/search (Phase 6 A2).

The contract that matters most: the API is a *window onto the engine*,
never a second implementation. Scores asserted here are compared
against direct ``search()`` calls on the same index and are exact, not
approximate.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING

from atlas.analysis.analyzer import query_analyzer
from atlas.query.processing import adapt_natural_language
from atlas.retrieval.engine import SearchMethod, matched_documents, search

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

    from tests.evaluation_support import FixtureStack

ANALYZER = query_analyzer()
SEARCH_URL = "/api/v1/search"


def _effective(query: str) -> str:
    """The query text the service will actually search (ADR 013 rules)."""
    adapted = adapt_natural_language(query, ANALYZER)
    return "" if adapted is None else adapted


def test_get_search_returns_ranked_results(client: TestClient, stack: FixtureStack) -> None:
    body = client.get(SEARCH_URL, params={"query": "telescope"}).json()
    effective = _effective("telescope")
    # The total is the engine's true candidate count, nothing else.
    expected_total = len(matched_documents(stack.index, effective, analyzer=ANALYZER))
    assert expected_total > 0
    assert body["total"] == expected_total
    assert body["method"] == "bm25"
    assert body["page"] == 1
    assert body["page_size"] == 10
    assert 0 < len(body["results"]) <= 10
    assert body["took_ms"] > 0.0  # measured, never estimated
    for item in body["results"]:
        assert item["doc_id"]
        assert isinstance(item["score"], float)
        assert item["source"]
        assert item["explanation"] is None  # explain not requested


def test_api_scores_match_the_engine_exactly(client: TestClient, stack: FixtureStack) -> None:
    body = client.get(SEARCH_URL, params={"query": "radio telescope", "explain": "true"}).json()
    effective = body["query"]["effective"]
    direct = search(
        stack.index,
        effective,
        SearchMethod.BM25,
        k=10,
        explain=True,
    )
    assert len(body["results"]) == len(direct)
    for item, result in zip(body["results"], direct, strict=True):
        assert item["doc_id"] == str(result.doc)
        # Exact equality: the API returns the engine's float unchanged.
        assert item["score"] == result.score
        assert item["explanation"] is not None
        assert math.fsum(c["value"] for c in item["explanation"]) == item["score"]


def test_natural_language_query_is_adapted_visibly(client: TestClient) -> None:
    body = client.get(SEARCH_URL, params={"query": "how do telescopes work"}).json()
    anatomy = body["query"]
    assert anatomy["original"] == "how do telescopes work"
    assert anatomy["adapted"] is True
    assert " OR " in anatomy["effective"]
    assert anatomy["tokens"]  # surface words + stems are reported
    assert all(token["stem"] for token in anatomy["tokens"])


def test_explicit_syntax_goes_through_untouched(client: TestClient) -> None:
    phrase = client.get(SEARCH_URL, params={"query": '"radio telescope"'}).json()
    assert phrase["query"]["adapted"] is False
    assert phrase["query"]["effective"] == '"radio telescope"'
    assert phrase["query"]["phrases"] == ["radio telescope"]

    boolean = client.get(SEARCH_URL, params={"query": "telescope AND radio"}).json()
    assert boolean["query"]["adapted"] is False
    assert boolean["query"]["effective"] == "telescope AND radio"


def test_syntax_error_is_a_clean_400(client: TestClient) -> None:
    response = client.get(SEARCH_URL, params={"query": "cat AND"})
    assert response.status_code == 400
    body = response.json()
    assert set(body) == {"detail", "code"}
    assert body["code"] == "invalid_query"


def test_stopword_only_query_is_an_honest_zero(client: TestClient) -> None:
    body = client.get(SEARCH_URL, params={"query": "the a on"}).json()
    assert body["total"] == 0
    assert body["results"] == []
    assert body["query"]["effective"] == ""


def test_pagination_slices_and_beyond_window_is_empty(client: TestClient) -> None:
    first = client.get(SEARCH_URL, params={"query": "telescope", "page_size": 2}).json()
    second = client.get(SEARCH_URL, params={"query": "telescope", "page_size": 2, "page": 2}).json()
    assert first["total"] == second["total"]
    assert {item["doc_id"] for item in first["results"]} & {
        item["doc_id"] for item in second["results"]
    } == set()  # pages do not overlap

    beyond = client.get(
        SEARCH_URL, params={"query": "telescope", "page_size": 10, "page": 50}
    ).json()
    assert beyond["results"] == []
    assert beyond["total"] == first["total"]  # true total survives


def test_limits_are_honest_422s(client: TestClient) -> None:
    too_long = client.get(SEARCH_URL, params={"query": "a" * 513})
    assert too_long.status_code == 422
    assert too_long.json()["code"] == "validation_error"

    big_page = client.get(SEARCH_URL, params={"query": "cat", "page_size": 51})
    assert big_page.status_code == 422

    big_window = client.get(SEARCH_URL, params={"query": "cat", "page": 101, "page_size": 10})
    assert big_window.status_code == 422

    empty = client.get(SEARCH_URL, params={"query": ""})
    assert empty.status_code == 422


def test_invalid_method_and_empty_body_are_validation_errors(client: TestClient) -> None:
    bad_method = client.get(SEARCH_URL, params={"query": "cat", "method": "nope"})
    assert bad_method.status_code == 422
    assert bad_method.json()["code"] == "validation_error"

    bad_body = client.post(SEARCH_URL, json={"query": "cat", "page": 0})
    assert bad_body.status_code == 422


def test_post_body_matches_get(client: TestClient) -> None:
    get_body = client.get(
        SEARCH_URL, params={"query": "galaxy survey", "page_size": 3, "explain": "true"}
    ).json()
    post_body = client.post(
        SEARCH_URL,
        json={"query": "galaxy survey", "page_size": 3, "explain": True},
    ).json()
    assert post_body["results"] == get_body["results"]
    assert post_body["total"] == get_body["total"]
    assert post_body["query"]["effective"] == get_body["query"]["effective"]


def test_boolean_method_returns_zero_scores(client: TestClient) -> None:
    body = client.get(SEARCH_URL, params={"query": "telescope", "method": "boolean"}).json()
    assert body["method"] == "boolean"
    assert body["total"] > 0
    assert all(item["score"] == 0.0 for item in body["results"])


def test_explain_breakdown_sums_exactly_to_score(client: TestClient) -> None:
    body = client.get(SEARCH_URL, params={"query": "telescope", "explain": "true"}).json()
    for item in body["results"]:
        assert item["explanation"]
        values = [component["value"] for component in item["explanation"]]
        assert math.fsum(values) == item["score"]
        assert all(component["name"] for component in item["explanation"])
