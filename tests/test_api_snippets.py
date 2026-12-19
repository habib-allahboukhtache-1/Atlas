"""Contract tests for A4 snippets on ``/api/v1/search`` results.

Runs against the real fixture stack (28 astronomy/volcano docs). The
assertions are structural invariants plus the values the committed
corpus actually produces - "telescope" matches 5 docs there, and every
highlight range must re-analyze to a stem of the effective query (the
snippet contract: highlights are query terms, nothing else).
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from atlas.analysis.analyzer import query_analyzer
from atlas.api.snippets import query_stems
from atlas.query.parser import parse_query

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

    from tests.evaluation_support import FixtureStack

ANALYZER = query_analyzer()
SEARCH_URL = "/api/v1/search"


def _stems_of(effective: str) -> frozenset[str]:
    return query_stems(parse_query(effective), ANALYZER)


def _assert_well_formed(snippet: Any) -> None:
    text: str = snippet["text"]
    assert text, "a rendered result never carries an empty snippet"
    previous_end = 0
    for highlight in snippet["highlights"]:
        start: int = highlight["start"]
        end: int = highlight["end"]
        assert 0 <= start < end <= len(text), "range must sit inside the text"
        assert start >= previous_end, "ranges ascend and never overlap"
        assert text[start:end], "a highlighted range is never empty"
        previous_end = end


def test_search_results_carry_well_formed_snippets(client: TestClient) -> None:
    body = client.get(SEARCH_URL, params={"query": "telescope", "page_size": 5}).json()
    assert body["total"] == 5  # the committed fixture corpus, real number
    assert body["results"], "expected results"
    for item in body["results"]:
        assert item["snippet"] is not None, "every fixture doc has a cleaned body"
        _assert_well_formed(item["snippet"])


def test_snippet_highlights_are_exactly_the_query_terms(client: TestClient) -> None:
    body = client.get(SEARCH_URL, params={"query": "telescope"}).json()
    stems = _stems_of(body["query"]["effective"])
    assert stems == frozenset({"telescop"})
    for item in body["results"]:
        snippet = item["snippet"]
        assert snippet is not None
        text = snippet["text"]
        for highlight in snippet["highlights"]:
            word = text[highlight["start"] : highlight["end"]]
            resolved = {token.text for token in ANALYZER.analyze(word)}
            assert resolved, "highlighted words analyze to something"
            assert resolved <= stems, f"{word!r} is not a query term"


def test_phrase_query_highlights_every_phrase_word(client: TestClient) -> None:
    body = client.get(SEARCH_URL, params={"query": '"radio telescope"'}).json()
    assert body["total"] == 1  # only the array doc carries the exact phrase
    item = body["results"][0]
    snippet = item["snippet"]
    assert snippet is not None
    words = {snippet["text"][h["start"] : h["end"]] for h in snippet["highlights"]}
    assert {"radio", "telescope"} <= words


def test_snippets_survive_explain_mode(client: TestClient) -> None:
    body = client.get(SEARCH_URL, params={"query": "telescope", "explain": "true"}).json()
    for item in body["results"]:
        assert item["explanation"], "X-ray requested"
        assert item["snippet"] is not None, "snippets and X-ray coexist"


def test_get_and_post_return_identical_snippets(client: TestClient) -> None:
    get_body = client.get(SEARCH_URL, params={"query": "volcano eruption"}).json()
    post_body = client.post(SEARCH_URL, json={"query": "volcano eruption"}).json()
    assert get_body["results"], "fixture corpus has volcano docs"
    by_id = {item["doc_id"]: item["snippet"] for item in post_body["results"]}
    for item in get_body["results"]:
        assert item["snippet"] == by_id[item["doc_id"]]


def test_snippets_are_deterministic_across_requests(client: TestClient) -> None:
    first = client.get(SEARCH_URL, params={"query": "galaxy survey"}).json()["results"]
    second = client.get(SEARCH_URL, params={"query": "galaxy survey"}).json()["results"]
    assert first == second


def test_missing_cleaned_body_means_null_snippet(stack: FixtureStack, client: TestClient) -> None:
    # The index row exists but the content file does not: the card still
    # renders from metadata and the snippet is honestly null - never a
    # fabricated passage, never a 500.
    body = client.get(SEARCH_URL, params={"query": "telescope", "page_size": 5}).json()
    victim = body["results"][1]["doc_id"]
    assert stack.content is not None  # the fixture stack always carries one
    (stack.content.root / "cleaned" / f"{victim}.txt").unlink()

    after = client.get(SEARCH_URL, params={"query": "telescope", "page_size": 5}).json()
    by_id = {item["doc_id"]: item["snippet"] for item in after["results"]}
    assert by_id[victim] is None
    others = [snippet for doc_id, snippet in by_id.items() if doc_id != victim]
    assert all(snippet is not None for snippet in others)


def test_snippet_budget_follows_the_settings(stack: FixtureStack) -> None:
    # A tight configured budget produces tight snippets (fixture words
    # are all shorter than the budget, so no single-word overflow).
    from fastapi.testclient import TestClient

    from atlas.api import create_app
    from atlas.config import isolated_settings

    settings = isolated_settings()
    settings.api.snippet_max_chars = 30
    app = create_app(
        settings=settings,
        store=stack.store,
        index=stack.index,
        engine=stack.engine,
        content=stack.content,
    )
    client = TestClient(app)
    body = client.get(SEARCH_URL, params={"query": "telescope", "page_size": 5}).json()
    for item in body["results"]:
        snippet = item["snippet"]
        assert snippet is not None
        assert len(snippet["text"]) <= 30
