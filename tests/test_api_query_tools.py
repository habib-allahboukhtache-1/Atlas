"""Contract tests for GET /api/v1/suggestions and GET /api/v1/autocomplete.

Also pins the synonym-expansion contract end to end (ADR 015): the
expansion is visible in the anatomy, its variants are exactly the terms
added, and explicit-syntax queries are never expanded or corrected.

Expected values come from real runs against the committed fixture
corpus (28 docs): "observatry" stems to "observatry", is not an index
term, and its nearest vocabulary term within distance 1 is
"observatori"; "telescop" has document frequency 5 there.
"""

from __future__ import annotations

import json
from typing import TYPE_CHECKING

from fastapi.testclient import TestClient

from atlas.api import create_app
from atlas.config import isolated_settings

if TYPE_CHECKING:
    from pathlib import Path

    from tests.evaluation_support import FixtureStack

SUGGEST_URL = "/api/v1/suggestions"
AUTOCOMPLETE_URL = "/api/v1/autocomplete"


# --- suggestions ---------------------------------------------------------------------


def test_suggestions_correct_typos_against_the_vocabulary(client: TestClient) -> None:
    body = client.get(SUGGEST_URL, params={"query": "observatry"}).json()
    assert body["query"] == "observatry"
    assert body["suggestions"] == [{"original": "observatry", "corrected": "observatori"}]
    assert body["took_ms"] >= 0.0  # measured, never estimated


def test_suggestions_empty_for_known_terms(client: TestClient) -> None:
    body = client.get(SUGGEST_URL, params={"query": "galaxy"}).json()
    assert body["suggestions"] == []


def test_suggestions_never_touch_explicit_syntax(client: TestClient) -> None:
    # Power users get exactly what they typed - no suggestions, and no
    # parse error either (the suggestions endpoint does not search).
    body = client.get(SUGGEST_URL, params={"query": "galaxy AND (survey OR map)"}).json()
    assert body["suggestions"] == []


def test_suggestions_enforce_the_query_length_limit(client: TestClient) -> None:
    response = client.get(SUGGEST_URL, params={"query": "a" * 513})
    assert response.status_code == 422
    assert response.json()["code"] == "validation_error"


# --- autocomplete --------------------------------------------------------------------


def test_autocomplete_returns_vocabulary_completions(client: TestClient) -> None:
    body = client.get(AUTOCOMPLETE_URL, params={"prefix": "tele"}).json()
    assert body["items"] == [
        {"text": "telescop", "source": "vocabulary", "weight": 5}
    ]  # the fixture corpus carries "telescop" in 5 docs
    assert body["took_ms"] >= 0.0


def test_autocomplete_merges_popular_past_queries(client: TestClient) -> None:
    # Search the same query three times, then autocomplete its prefix:
    # the past queries surface next to the vocabulary term.
    for _ in range(3):
        client.get("/api/v1/search", params={"query": "telescope"})
    body = client.get(AUTOCOMPLETE_URL, params={"prefix": "telescop"}).json()
    by_source = {item["source"]: item for item in body["items"]}
    assert by_source["vocabulary"]["text"] == "telescop"
    assert by_source["vocabulary"]["weight"] == 5
    assert by_source["queries"]["text"] == "telescope"
    assert by_source["queries"]["weight"] == 3
    # Ranked by weight: the df-5 term comes before the 3-search query.
    assert body["items"][0]["source"] == "vocabulary"


def test_autocomplete_prefix_is_case_insensitive(client: TestClient) -> None:
    body = client.get(AUTOCOMPLETE_URL, params={"prefix": "TELE"}).json()
    assert [item["text"] for item in body["items"]] == ["telescop"]


def test_autocomplete_empty_prefix_returns_top_terms(client: TestClient) -> None:
    body = client.get(AUTOCOMPLETE_URL, params={"prefix": "", "limit": 3}).json()
    assert len(body["items"]) == 3
    weights = [item["weight"] for item in body["items"] if item["source"] == "vocabulary"]
    assert weights == sorted(weights, reverse=True)  # frequency order


def test_autocomplete_limit_is_bounded(client: TestClient) -> None:
    small = client.get(AUTOCOMPLETE_URL, params={"prefix": "", "limit": 2}).json()
    assert len(small["items"]) <= 2
    assert client.get(AUTOCOMPLETE_URL, params={"limit": 0}).status_code == 422
    assert client.get(AUTOCOMPLETE_URL, params={"limit": 21}).status_code == 422


# --- synonym expansion through the API -------------------------------------------------


def _synonym_app(stack: FixtureStack, syn_path: Path) -> TestClient:
    settings = isolated_settings()
    settings.api.synonyms_path = syn_path
    app = create_app(
        settings=settings,
        store=stack.store,
        index=stack.index,
        engine=stack.engine,
        content=stack.content,
    )
    return TestClient(app)


def test_synonym_expansion_is_visible_and_exact(stack: FixtureStack, tmp_path: Path) -> None:
    syn_path = tmp_path / "synonyms.json"
    syn_path.write_text(json.dumps({"galaxi": ["star"]}), encoding="utf-8")
    client = _synonym_app(stack, syn_path)

    body = client.get("/api/v1/search", params={"query": "galaxy"}).json()
    anatomy = body["query"]
    assert anatomy["original"] == "galaxy"
    assert anatomy["adapted"] is True
    # The expansion is exactly the terms added - the UI removes these.
    assert anatomy["expansions"] == [{"term": "galaxi", "variants": ["star"]}]
    assert anatomy["effective"] == "galaxi OR star"
    # OR-expansion can only grow the candidate set, never shrink it.
    plain = client_total_without_synonyms(stack, "galaxy")
    assert body["total"] >= plain


def client_total_without_synonyms(stack: FixtureStack, query: str) -> int:
    from atlas.analysis.analyzer import query_analyzer
    from atlas.query.processing import adapt_natural_language
    from atlas.retrieval.engine import matched_documents

    analyzer = query_analyzer()
    effective = adapt_natural_language(query, analyzer)
    assert effective is not None
    return len(matched_documents(stack.index, effective, analyzer=analyzer))


def test_synonyms_never_touch_explicit_queries(stack: FixtureStack, tmp_path: Path) -> None:
    syn_path = tmp_path / "synonyms.json"
    syn_path.write_text(json.dumps({"galaxi": ["star"]}), encoding="utf-8")
    client = _synonym_app(stack, syn_path)

    body = client.get("/api/v1/search", params={"query": '"galaxy"'}).json()
    assert body["query"]["adapted"] is False
    assert body["query"]["expansions"] == []
    assert body["query"]["effective"] == '"galaxy"'
