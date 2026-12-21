"""Crawler fetch + crawl-loop tests against the fake web server.

(Phase 8, ADR 023.) Every network touch is the local fake site from
`tests/fakeweb.py`; the SSRF policy allows loopback only inside
these tests (its default refusal is tested in test_crawler_policy).
"""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from atlas.crawler.crawl import CrawlEngine, FetchedPage, extract_links
from atlas.crawler.fetch import Fetcher, origin_of
from atlas.crawler.frontier import Frontier
from atlas.crawler.history import CrawlHistory
from atlas.crawler.policy import CrawlPolicy, SsrfError
from atlas.crawler.robots import RobotsCache
from tests.fakeweb import start_fake_site

if TYPE_CHECKING:
    from collections.abc import Iterator

    from tests.fakeweb import FakeSite


@pytest.fixture()
def site() -> Iterator[FakeSite]:
    with start_fake_site() as running:
        yield running


def _policy(**overrides: object) -> CrawlPolicy:
    defaults: dict[str, object] = {
        "allowed_domains": frozenset({"127.0.0.1"}),
        "allow_loopback": True,
        "requests_per_second": 1000.0,
        "request_timeout": 10.0,
        "max_attempts": 2,
    }
    defaults.update(overrides)
    return CrawlPolicy(**defaults)  # type: ignore[arg-type]


def _fetcher(policy: CrawlPolicy | None = None) -> Fetcher:
    return Fetcher(policy=policy or _policy(), sleep=lambda _seconds: None)


# --- fetch ------------------------------------------------------------------


def test_fetch_page_and_headers(site: FakeSite) -> None:
    result = _fetcher().fetch(site.url("/about.html"))
    assert result.status == 200
    assert result.content_type == "text/html"
    assert b"observatory" in (result.body or b"")
    assert result.etag and result.last_modified
    assert result.elapsed_s >= 0.0


def test_conditional_request_yields_304(site: FakeSite) -> None:
    fetcher = _fetcher()
    first = fetcher.fetch(site.url("/about.html"))
    second = fetcher.fetch(site.url("/about.html"), etag=first.etag)
    assert second.status == 304
    assert second.not_modified is True
    assert second.body is None


def test_redirect_followed_and_recorded(site: FakeSite) -> None:
    result = _fetcher().fetch(site.url("/redirect?to=/about.html"))
    assert result.status == 200
    assert result.final_url.endswith("/about.html")
    assert result.requested_url.endswith("/redirect?to=/about.html")


def test_redirect_limit_enforced(site: FakeSite) -> None:
    fetcher = _fetcher(_policy(max_redirects=0))
    with pytest.raises(ValueError, match="too many redirects"):
        fetcher.fetch(site.url("/redirect?to=/about.html"))


def test_redirect_to_private_address_refused(site: FakeSite) -> None:
    # The fake site redirects to a private address. Allowlisted so the
    # ONLY possible refusal is the per-hop SSRF address check.
    fetcher = _fetcher(_policy(allowed_domains=frozenset({"127.0.0.1", "10.0.0.1"})))
    with pytest.raises(SsrfError, match="non-public"):
        fetcher.fetch(site.url("/redirect?to=http://10.0.0.1/secret"))


def test_non_http_scheme_refused() -> None:
    with pytest.raises(SsrfError, match="non-http"):
        _fetcher().fetch("file:///etc/passwd")


def test_empty_allowlist_refuses_everything(site: FakeSite) -> None:
    fetcher = _fetcher(_policy(allowed_domains=frozenset()))
    with pytest.raises(SsrfError, match="allowlist"):
        fetcher.fetch(site.url("/about.html"))


def test_oversized_response_refused(site: FakeSite) -> None:
    fetcher = _fetcher(_policy(max_page_bytes=1000))
    with pytest.raises(ValueError, match="exceeds"):
        fetcher.fetch(site.url("/big"))


def test_disallowed_content_type_refused(site: FakeSite) -> None:
    fetcher = _fetcher()
    with pytest.raises(ValueError, match="content-type"):
        fetcher.fetch(site.url("/robots.txt"), accept="text/html")


def test_5xx_retried_then_returned(site: FakeSite) -> None:
    sleeps: list[float] = []
    fetcher = Fetcher(policy=_policy(max_attempts=3), sleep=sleeps.append)
    result = fetcher.fetch(site.url("/error/500"))
    assert result.status == 500
    # Two retries: exponential backoff sleeps of 0.5 s then 1 s (plus
    # any politeness waits, which are tiny at high rps).
    backoff = [value for value in sleeps if value >= 0.5]
    assert backoff == [0.5, 1.0]
    assert len(site.request_times("/error/500")) == 3


def test_timeout_retried_then_raised(site: FakeSite) -> None:
    fetcher = _fetcher(_policy(request_timeout=0.05, max_attempts=2))
    with pytest.raises(OSError):
        fetcher.fetch(site.url("/slow?ms=500"))


def test_origin_of() -> None:
    assert origin_of("http://127.0.0.1:8080/x") == "http://127.0.0.1:8080"
    assert origin_of("https://example.com/a?b=1") == "https://example.com"


# --- crawl loop -------------------------------------------------------------


def _engine(
    site: FakeSite, **policy_overrides: object
) -> tuple[CrawlEngine, list[FetchedPage], list[float]]:
    pages: list[FetchedPage] = []
    policy = _policy(**policy_overrides)
    fetcher = Fetcher(policy=policy, sleep=lambda _s: None)
    engine = CrawlEngine(
        policy=policy,
        fetcher=fetcher,
        robots=RobotsCache(fetcher=fetcher),
        history=CrawlHistory(),
        on_page=pages.append,
    )
    return engine, pages, fetcher.waits


def test_crawl_respects_robots_and_depth(site: FakeSite) -> None:
    engine, pages, _waits = _engine(site, max_depth=1)
    engine.seed([site.url("/")])
    stats = engine.run()
    crawled = {page.final_url for page in pages}
    assert site.url("/") in crawled
    assert site.url("/about.html") in crawled
    # robots-disallowed and never requested:
    assert "/private/secret.html" not in site.request_paths()
    assert stats.blocked_by_robots >= 1
    # depth 1 stops before sub/page2.html's link target:
    assert site.url("/deep.html") not in crawled


def test_crawl_dedupes_canonical_urls(site: FakeSite) -> None:
    engine, pages, _waits = _engine(site)
    engine.seed([site.url("/")])
    engine.run()
    requested = site.request_paths()
    # Fragment + tracking-param links collapse into one URL...
    assert all("utm_source" not in path for path in requested)
    # ...and a redirect target is requested at most twice (direct link
    # + redirect hop) but DELIVERED once (the engine's final-URL dedupe).
    assert requested.count("/about.html") <= 2
    delivered = [p.final_url for p in pages if p.final_url.endswith("/about.html")]
    assert len(delivered) == 1


def test_crawl_records_history_and_resumes(tmp_path: object) -> None:
    from pathlib import Path

    root = Path(str(tmp_path))
    with start_fake_site() as site:
        history = CrawlHistory(path=root / "history.json")
        frontier_path = root / "frontier.json"
        pages: list[FetchedPage] = []
        policy = _policy()
        fetcher = Fetcher(policy=policy, sleep=lambda _s: None)
        engine = CrawlEngine(
            policy=policy,
            fetcher=fetcher,
            robots=RobotsCache(fetcher=fetcher),
            history=history,
            frontier=Frontier.load(frontier_path),
            on_page=pages.append,
            frontier_path=frontier_path,
        )
        engine.seed([site.url("/")])
        first = engine.run(max_pages=2)
        assert first.fetched == 2
        assert len(Frontier.load(frontier_path)) > 0  # pending work persisted

        # "Restart": fresh engine, state loaded from disk, same seed.
        pages2: list[FetchedPage] = []
        engine2 = CrawlEngine(
            policy=policy,
            fetcher=fetcher,
            robots=RobotsCache(fetcher=fetcher),
            history=CrawlHistory(path=root / "history.json"),
            frontier=Frontier.load(frontier_path),
            on_page=pages2.append,
            frontier_path=frontier_path,
        )
        engine2.seed([site.url("/")])
        second = engine2.run()
        all_urls = [p.final_url for p in pages + pages2]
        assert len(all_urls) == len(set(all_urls))  # nothing fetched twice
        assert second.fetched > 0

        # A third run has nothing left: resume-aware seeding skips it all.
        third_engine = CrawlEngine(
            policy=policy,
            fetcher=fetcher,
            robots=RobotsCache(fetcher=fetcher),
            history=CrawlHistory(path=root / "history.json"),
            on_page=lambda _p: None,
        )
        assert third_engine.seed([site.url("/")]) == 0


def test_crawl_sitemap_seeding(site: FakeSite) -> None:
    engine, _pages, _waits = _engine(site)
    pushed = engine.seed_from_sitemap(site.url("/sitemap-index.xml"))
    assert pushed == 2  # sitemap index -> sitemap -> two URLs
    urls = []
    while (entry := engine.frontier.pop()) is not None:
        urls.append(entry.url)
    assert any(url.endswith("/about.html") for url in urls)
    assert any(url.endswith("/sub/page2.html") for url in urls)


def test_politeness_wait_uses_robots_crawl_delay(site: FakeSite) -> None:
    engine, _pages, waits = _engine(site, requests_per_second=1000.0)
    engine.seed([site.url("/"), site.url("/about.html")])
    engine.run()
    # robots.txt says Crawl-delay: 0.05 -> later same-origin requests wait.
    assert waits and all(w >= 0.0 for w in waits)
    assert any(w > 0.04 for w in waits)


def test_real_politeness_timing_on_the_fake_server(site: FakeSite) -> None:
    # Real (tiny) sleeps: ALL requests to the origin are spaced, redirect
    # hops and the robots fetch included (politeness lives in the fetcher).
    policy = _policy(requests_per_second=20.0)
    fetcher = Fetcher(policy=policy)  # real time.sleep
    engine = CrawlEngine(
        policy=policy,
        fetcher=fetcher,
        robots=RobotsCache(fetcher=fetcher),
        history=CrawlHistory(),
        on_page=lambda _page: None,
    )
    engine.frontier.push(site.url("/about.html"))
    engine.frontier.push(site.url("/sub/page2.html"))
    engine.run()
    import itertools
    import statistics

    times = sorted(moment for _path, moment in site.requests)
    assert len(times) >= 3
    gaps = [later - earlier for earlier, later in itertools.pairwise(times)]
    # Server-arrival timestamps carry scheduling noise (~10 ms), so assert
    # the spacing robustly: nothing is back-to-back and the typical gap is
    # the full 1/20 s interval.
    assert min(gaps) >= 0.02
    assert statistics.median(gaps) >= 0.045


def test_link_extraction() -> None:
    html = '<a href="/a">A</a><a href="b.html">B</a><a>no href</a><a href="#x">X</a>'
    assert extract_links(html) == ["/a", "b.html", "#x"]


def test_failure_tombstones_after_threshold(site: FakeSite) -> None:
    from atlas.crawler.crawl import CrawlStats

    engine, _pages, _waits = _engine(site, tombstone_after_failures=2)
    stats = CrawlStats()
    for _ in range(2):
        engine._crawl_one(site.url("/error/500"), 0, stats)
    record = engine.history.get(site.url("/error/500"))
    assert record is not None and record.tombstoned
    assert stats.errors == 2


def test_404_tombstones_immediately(site: FakeSite) -> None:
    from atlas.crawler.crawl import CrawlStats

    engine, _pages, _waits = _engine(site)
    stats = CrawlStats()
    engine._crawl_one(site.url("/missing.html"), 0, stats)
    record = engine.history.get(site.url("/missing.html"))
    assert record is not None and record.tombstoned
    assert stats.errors == 1


def test_not_modified_on_second_crawl(site: FakeSite) -> None:
    engine, pages, _waits = _engine(site)
    engine.frontier.push(site.url("/about.html"))
    engine.run()
    about_deliveries = [p for p in pages if p.final_url.endswith("/about.html")]
    assert len(about_deliveries) == 1
    # A later crawl starts with a fresh frontier; history persists.
    engine.frontier = Frontier()
    engine.frontier.push(site.url("/about.html"))
    stats = engine.run()
    assert stats.not_modified == 1
    # Unchanged page never delivered twice.
    assert len([p for p in pages if p.final_url.endswith("/about.html")]) == 1
