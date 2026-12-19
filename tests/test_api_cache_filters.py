"""Contract tests for the ADR 016 surface: filters and the search cache (A6).

Two correctness rules dominate this file:

- **Filters never distort ranking**: a filtered response's scores are
  the engine's, unchanged, and ``total`` is the true post-filter
  candidate count - a query filtered down to nothing is an honest
  empty page, never an error, never a fallback;
- **The cache never lies**: hits re-render against the live store (ADR
  016 amendment), so snippets stay honest even when body files change
  without a re-index, and every index version change drops every
  entry.

Fixture facts (probed, not assumed): 28 docs, all ``language=en``, all
``content_kind=application/jsonl``, none dated, sources
``scifact://fixture-NN`` - so every document filters under its own
``fixture-NN`` host, and "telescope" matches exactly 5 of them.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, date, datetime
from typing import TYPE_CHECKING, cast

import pytest

from atlas.analysis.tokens import Token, TokenStream
from atlas.api.cache import SearchCache
from atlas.api.filters import DocumentFilters, domain_of, matches_filters
from atlas.ingestion.models import ContentKind, Document
from atlas.retrieval.engine import SearchMethod, search

if TYPE_CHECKING:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from atlas.api.search_service import RankingSnapshot
    from tests.evaluation_support import FixtureStack

SEARCH_URL = "/api/v1/search"


def _cache_of(client: TestClient) -> SearchCache[RankingSnapshot]:
    """The live cache behind the client's app (built on the first search)."""
    app = cast("FastAPI", client.app)
    cache = app.state.services.search_cache
    assert cache is not None, "the cache is built lazily on the first search"
    return cast("SearchCache[RankingSnapshot]", cache)


# --- unit: the LRU itself -----------------------------------------------------


def test_cache_rejects_non_positive_capacity() -> None:
    with pytest.raises(ValueError):
        SearchCache(0)
    with pytest.raises(ValueError):
        SearchCache(-1)


def test_cache_put_then_get_returns_the_value() -> None:
    cache: SearchCache[str] = SearchCache(4)
    assert cache.get("k", 1) is None
    cache.put("k", 1, "v")
    assert cache.get("k", 1) == "v"
    assert len(cache) == 1


def test_cache_lru_evicts_least_recently_used() -> None:
    cache: SearchCache[str] = SearchCache(2)
    cache.put("a", 1, "A")
    cache.put("b", 1, "B")
    assert cache.get("a", 1) == "A"  # a get refreshes recency
    cache.put("c", 1, "C")  # full now: "b" is the least recently used
    assert cache.get("b", 1) is None
    assert cache.get("a", 1) == "A"
    assert cache.get("c", 1) == "C"
    assert len(cache) == 2


def test_cache_version_change_drops_every_entry() -> None:
    cache: SearchCache[str] = SearchCache(4)
    cache.put("k", 1, "v")
    assert cache.get("k", 2) is None  # version 2 request: stale entries cleared
    assert len(cache) == 0
    cache.put("k", 2, "v2")
    assert cache.get("k", 2) == "v2"


# --- unit: the filter predicates -----------------------------------------------


def test_domain_of_prefers_host_then_scheme() -> None:
    assert domain_of("https://Example.COM/path?q=1") == "example.com"
    assert domain_of("scifact://fixture-26") == "fixture-26"  # host wins over scheme
    assert domain_of("scifact:doc-1") == "scifact"  # no host: the scheme is the domain
    assert domain_of("/local/notes.md") == ""  # neither: honest empty domain


def _make_doc(
    *,
    source: str = "scifact://fixture-01",
    language: str | None = "en",
    published_at: datetime | None = None,
    kind: ContentKind = ContentKind.PLAIN_TEXT,
) -> Document:
    """One synthetic document for filter unit tests (no store needed)."""
    return Document.new(
        canonical_source=source,
        content_kind=kind,
        content_hash="0" * 64,
        source_system="test",
        language=language,
        published_at=published_at,
    )


def test_matches_filters_requires_every_present_dimension() -> None:
    dated = _make_doc(
        source="https://example.com/post",
        published_at=datetime(2024, 5, 1, tzinfo=UTC),
        kind=ContentKind.HTML,
    )
    undated = _make_doc()

    assert matches_filters(dated, DocumentFilters())  # nothing filters: everything passes
    assert matches_filters(dated, DocumentFilters(domain="example.com", language="en"))
    assert not matches_filters(dated, DocumentFilters(domain="scifact"))
    assert not matches_filters(dated, DocumentFilters(language="fr"))
    assert not matches_filters(dated, DocumentFilters(content_kind="text/plain"))
    assert matches_filters(
        dated, DocumentFilters(date_from=date(2024, 1, 1), date_to=date(2024, 12, 31))
    )
    assert not matches_filters(dated, DocumentFilters(date_from=date(2024, 6, 1)))
    assert not matches_filters(dated, DocumentFilters(date_to=date(2024, 4, 30)))

    # ADR 016: a document without a date never matches a date filter.
    assert matches_filters(undated, DocumentFilters(language="en"))
    assert not matches_filters(undated, DocumentFilters(date_from=date(2000, 1, 1)))
    assert not matches_filters(undated, DocumentFilters(date_to=date(2099, 12, 31)))


# --- API: the cache in the request path -----------------------------------------


def test_repeated_query_is_served_identical_but_honest(client: TestClient) -> None:
    first = client.get(SEARCH_URL, params={"query": "telescope"}).json()
    second = client.get(SEARCH_URL, params={"query": "telescope"}).json()
    assert len(_cache_of(client)) == 1  # one entry, not two
    assert first["total"] == second["total"]
    assert first["query"] == second["query"]
    assert first["results"] == second["results"]
    # Each response measures its own real work; neither re-serves the other's number.
    assert first["took_ms"] > 0.0
    assert second["took_ms"] > 0.0


def test_cache_hit_rebuilds_snippets_from_the_live_store(
    client: TestClient, stack: FixtureStack
) -> None:
    """ADR 016 amendment: the ranking is cached, the rendering is not."""
    body = client.get(SEARCH_URL, params={"query": "telescope", "page_size": 5}).json()
    victim = body["results"][1]["doc_id"]
    assert stack.content is not None  # the fixture stack always carries one
    (stack.content.root / "cleaned" / f"{victim}.txt").unlink()

    after = client.get(SEARCH_URL, params={"query": "telescope", "page_size": 5}).json()
    assert len(_cache_of(client)) == 1  # the hit re-rendered; no second entry
    by_id = {item["doc_id"]: item["snippet"] for item in after["results"]}
    assert by_id[victim] is None  # honest null on a cache hit, never stale text
    assert sum(1 for snippet in by_id.values() if snippet is not None) == 4


def test_index_version_change_drops_every_entry(client: TestClient, stack: FixtureStack) -> None:
    client.get(SEARCH_URL, params={"query": "telescope"})
    client.get(SEARCH_URL, params={"query": "radio telescope"})
    assert len(_cache_of(client)) == 2

    version_before = stack.index.manifest_version
    stack.index.add_document(
        uuid.uuid4(),
        {"body": TokenStream((Token(text="cachetest", position=0, start=0, end=9),))},
    )
    assert stack.index.manifest_version == version_before + 1

    again = client.get(SEARCH_URL, params={"query": "telescope"}).json()
    # The old keys carry the old version and are unreachable; the cache
    # drops them instead of leaking memory, and stores the fresh entry.
    assert len(_cache_of(client)) == 1
    assert again["total"] == 5


def test_cache_key_includes_every_request_dimension(client: TestClient) -> None:
    client.get(SEARCH_URL, params={"query": "telescope", "method": "bm25"})
    client.get(SEARCH_URL, params={"query": "telescope", "method": "tfidf"})
    client.get(SEARCH_URL, params={"query": "telescope", "page": 2})
    client.get(SEARCH_URL, params={"query": "telescope", "domain": "fixture-26"})
    assert len(_cache_of(client)) == 4  # each distinct request is its own entry


# --- API: filters in the request path --------------------------------------------


def test_domain_filter_selects_one_document(client: TestClient, stack: FixtureStack) -> None:
    """Fixture sources are ``scifact://fixture-NN``: the host is the domain."""
    body = client.get(SEARCH_URL, params={"query": "telescope", "domain": "fixture-26"}).json()
    assert body["total"] == 1
    assert len(body["results"]) == 1
    assert body["results"][0]["source"] == "scifact://fixture-26"

    # The surviving result keeps its unfiltered engine score exactly.
    effective = body["query"]["effective"]
    unfiltered = search(stack.index, effective, SearchMethod.BM25, k=10)
    kept = next(result for result in unfiltered if str(result.doc) == body["results"][0]["doc_id"])
    assert body["results"][0]["score"] == kept.score


def test_unknown_domain_is_an_honest_empty(client: TestClient) -> None:
    body = client.get(SEARCH_URL, params={"query": "telescope", "domain": "nonexistent"}).json()
    assert body["total"] == 0
    assert body["results"] == []
    assert body["query"]["original"] == "telescope"  # anatomy stays intact


def test_language_and_content_kind_filters(client: TestClient) -> None:
    for params in ({"language": "en"}, {"content_kind": "application/jsonl"}):
        body = client.get(SEARCH_URL, params={"query": "telescope", **params}).json()
        assert body["total"] == 5, params
    for params in ({"language": "fr"}, {"content_kind": "text/html"}):
        body = client.get(SEARCH_URL, params={"query": "telescope", **params}).json()
        assert body["total"] == 0, params
        assert body["results"] == [], params


def test_date_filter_never_matches_undated_docs(client: TestClient) -> None:
    """Every fixture document is undated (``published_at`` is null)."""
    cases = (
        {"date_from": "2000-01-01"},
        {"date_to": "2099-12-31"},
        {"date_from": "2020-01-01", "date_to": "2020-12-31"},
    )
    for params in cases:
        body = client.get(SEARCH_URL, params={"query": "telescope", **params}).json()
        assert body["total"] == 0, params
        assert body["results"] == [], params


def test_filters_combine_with_and(client: TestClient) -> None:
    both = client.get(
        SEARCH_URL, params={"query": "telescope", "domain": "fixture-26", "language": "en"}
    ).json()
    assert both["total"] == 1

    conflicting = client.get(
        SEARCH_URL, params={"query": "telescope", "domain": "fixture-26", "language": "fr"}
    ).json()
    assert conflicting["total"] == 0
    assert conflicting["results"] == []


def test_filtered_ranking_matches_the_engine_exactly(
    client: TestClient, stack: FixtureStack
) -> None:
    """ADR 016: filters select the candidate set; they never touch scoring.

    Every fixture document is ``language=en``, so this filter keeps the
    full candidate set - the filtered response must be the engine's,
    score for score and order for order.
    """
    body = client.get(
        SEARCH_URL, params={"query": "telescope", "language": "en", "explain": "true"}
    ).json()
    effective = body["query"]["effective"]
    direct = search(stack.index, effective, SearchMethod.BM25, k=10, explain=True)
    assert body["total"] == len(direct) == 5
    assert len(body["results"]) == len(direct)
    for item, result in zip(body["results"], direct, strict=True):
        assert item["doc_id"] == str(result.doc)
        # Exact equality: the API returns the engine's float unchanged.
        assert item["score"] == result.score
        assert math.fsum(component["value"] for component in item["explanation"]) == item["score"]


def test_invalid_date_is_a_clean_422(client: TestClient) -> None:
    response = client.get(SEARCH_URL, params={"query": "telescope", "date_from": "yesterday"})
    assert response.status_code == 422
    body = response.json()
    assert set(body) == {"detail", "code"}
    assert body["code"] == "validation_error"


def test_post_body_filters_match_get(client: TestClient) -> None:
    post = client.post(
        SEARCH_URL, json={"query": "telescope", "domain": "fixture-26", "language": "en"}
    ).json()
    get = client.get(
        SEARCH_URL, params={"query": "telescope", "domain": "fixture-26", "language": "en"}
    ).json()
    assert post["total"] == get["total"] == 1
    assert post["results"] == get["results"]
