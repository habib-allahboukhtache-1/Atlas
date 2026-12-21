"""The crawl loop (Phase 8, ADR 023): polite, resumable, sitemap-aware.

One run: pop the frontier (priority, depth) -> robots check ->
per-domain politeness wait -> conditional fetch (ETag/Last-Modified
from the history) -> record the outcome -> extract and push links
(depth+1, within the allowlist and depth limit) -> hand the page to
the caller's ``on_page`` callback (the ingestion stage).

Resumability: the frontier is in-memory per run, but the crawl
history remembers everything fetched - :meth:`CrawlEngine.seed`
re-pushes known URLs only when they are *not* freshly crawled, so an
interrupted crawl resumed from history ends at the same index as an
uninterrupted one (pinned by a reliability test).

Politeness: a per-origin last-request clock; the wait is
``max(1/rps, robots crawl-delay)`` minus the elapsed time, slept with
the injectable ``sleep`` (tests assert the requested waits instead of
waiting).

Redirects are followed by the fetcher (each hop checked); the final
URL is what the history records, and links are resolved against it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from html.parser import HTMLParser
from typing import TYPE_CHECKING

from atlas.crawler.fetch import Fetcher, origin_of
from atlas.crawler.frontier import Frontier
from atlas.crawler.policy import SsrfError, host_allowed, parse_host
from atlas.crawler.sitemap import parse_sitemap
from atlas.ingestion.hashing import content_hash as sha256_hex

if TYPE_CHECKING:
    from collections.abc import Callable
    from pathlib import Path

    from atlas.crawler.fetch import FetchResult
    from atlas.crawler.history import CrawlHistory
    from atlas.crawler.policy import CrawlPolicy
    from atlas.crawler.robots import RobotsCache

__all__ = ["CrawlEngine", "CrawlStats", "FetchedPage", "extract_links"]


class _LinkExtractor(HTMLParser):
    """Collect <a href> targets from HTML (stdlib, no parser dep)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag != "a":
            return
        for name, value in attrs:
            if name == "href" and value:
                self.links.append(value.strip())
                return


def extract_links(html: str) -> list[str]:
    """All <a href> values in document order (duplicates kept for dedupe)."""
    parser = _LinkExtractor()
    parser.feed(html)
    parser.close()
    return parser.links


@dataclass(frozen=True, slots=True)
class FetchedPage:
    """One successfully fetched page handed to the ingestion stage."""

    url: str
    final_url: str
    status: int
    content_type: str
    body: bytes
    elapsed_s: float
    not_modified: bool
    content_hash: str


@dataclass(slots=True)
class CrawlStats:
    """What one crawl run did - every counter is real."""

    fetched: int = 0
    not_modified: int = 0
    blocked_by_robots: int = 0
    errors: int = 0
    sitemap_urls: int = 0
    pages_delivered: int = 0
    duration_s: float = 0.0


@dataclass(slots=True)
class CrawlEngine:
    """One resumable polite crawl over an allowlisted site."""

    policy: CrawlPolicy
    fetcher: Fetcher
    robots: RobotsCache
    history: CrawlHistory
    frontier: Frontier = field(default_factory=Frontier)
    on_page: Callable[[FetchedPage], None] | None = None
    frontier_path: Path | None = None
    """When set, the frontier persists here across runs (resumable crawl)."""
    _delivered: set[str] = field(default_factory=set)
    """Final URLs already handed to ``on_page`` this run (redirect dedupe)."""

    # -- seeding ----------------------------------------------------------
    def seed(self, urls: list[str], *, depth: int = 0, priority: int = 0) -> int:
        """Push seed URLs (resume-aware: skip freshly crawled ones)."""
        pushed = 0
        for url in urls:
            record = self.history.get(url)
            if record is not None and record.last_crawled_at is not None:
                continue
            if self.frontier.push(url, depth=depth, priority=priority):
                pushed += 1
        return pushed

    def seed_from_sitemap(self, sitemap_url: str, *, max_sitemaps: int = 20) -> int:
        """Fetch a sitemap (or index) and push every URL found."""
        pending = [sitemap_url]
        seen_maps: set[str] = set()
        pushed = 0
        while pending and len(seen_maps) < max_sitemaps:
            current = pending.pop(0)
            if current in seen_maps:
                continue
            seen_maps.add(current)
            try:
                result = self.fetcher.fetch(current, accept="application/xml,text/xml")
            except (SsrfError, OSError, ValueError):
                continue
            if result.status != 200 or result.body is None:
                continue
            try:
                sitemap = parse_sitemap(result.body)
            except ValueError:
                continue
            from urllib.parse import urljoin

            pending.extend(urljoin(current, child) for child in sitemap.sitemaps)
            for raw_url in sitemap.urls:
                # <loc> values may be relative to the sitemap's own URL.
                url = urljoin(current, raw_url)
                scheme, host = parse_host(url)
                if (
                    scheme in ("http", "https")
                    and host_allowed(host, self.policy.allowed_domains)
                    and self.frontier.push(url, depth=1, priority=1)
                ):
                    pushed += 1
        return pushed

    # -- the loop ---------------------------------------------------------
    def run(self, *, max_pages: int | None = None) -> CrawlStats:
        """Crawl until the frontier empties or the page budget is spent."""
        started = time.perf_counter()
        stats = CrawlStats()
        budget = self.policy.max_pages if max_pages is None else max_pages
        processed = 0
        try:
            while processed < budget:
                entry = self.frontier.pop()
                if entry is None:
                    break
                processed += 1
                self._crawl_one(entry.url, entry.depth, stats)
        finally:
            # Even after an exception (or a budget stop) the remaining
            # frontier is persisted: the next run resumes exactly here.
            if self.frontier_path is not None:
                self.frontier.save(self.frontier_path)
        stats.duration_s = time.perf_counter() - started
        return stats

    def _crawl_one(self, url: str, depth: int, stats: CrawlStats) -> None:
        record = self.history.get(url)
        if self.policy.respect_robots:
            rules = self.robots.rules_for(origin_of(url))
            from urllib.parse import urlsplit

            if not rules.can_fetch(urlsplit(url).path or "/"):
                self.history.record_robots_blocked(url)
                stats.blocked_by_robots += 1
                return
            crawl_delay = rules.crawl_delay
        else:
            crawl_delay = None

        # Politeness is enforced inside the fetcher (every hop, robots
        # and sitemaps included): pass the robots crawl-delay along.
        try:
            result = self.fetcher.fetch(
                url,
                etag=record.etag if record else None,
                last_modified=record.last_modified if record else None,
                crawl_delay=crawl_delay,
            )
        except (SsrfError, OSError, ValueError) as error:
            self.history.record_failure(
                url,
                f"{type(error).__name__}: {error}",
                tombstone_after=self.policy.tombstone_after_failures,
            )
            stats.errors += 1
            return

        if result.not_modified:
            self.history.record_not_modified(url)
            stats.not_modified += 1
            return
        if result.status >= 500 or result.status == 429:
            self.history.record_failure(
                url,
                f"HTTP {result.status}",
                tombstone_after=self.policy.tombstone_after_failures,
            )
            stats.errors += 1
            return
        if result.status in (404, 410):
            # Definitive absence: tombstone immediately.
            self.history.record_failure(url, f"HTTP {result.status}", tombstone_after=1)
            stats.errors += 1
            return
        if result.status != 200 or result.body is None:
            stats.errors += 1
            return

        digest = sha256_hex(result.body)
        known = self.history.get(result.final_url)
        self.history.record_success(
            url,
            status=result.status,
            final_url=result.final_url,
            etag=result.etag,
            last_modified=result.last_modified,
            content_hash=digest,
        )
        stats.fetched += 1
        if result.final_url != url and known is not None and known.content_hash == digest:
            # A redirect led to content an earlier run already delivered:
            # the document is not handed over again (idempotent anyway).
            return
        page = FetchedPage(
            url=url,
            final_url=result.final_url,
            status=result.status,
            content_type=result.content_type,
            body=result.body,
            elapsed_s=result.elapsed_s,
            not_modified=False,
            content_hash=digest,
        )
        # A redirect hop may reach a document already delivered this run
        # (e.g. /redirect -> /about.html after /about.html itself): the
        # document is delivered once; ingestion is idempotent anyway.
        if self.on_page is not None and result.final_url not in self._delivered:
            self._delivered.add(result.final_url)
            self.on_page(page)
            stats.pages_delivered += 1
        if depth < self.policy.max_depth and result.content_type in (
            "text/html",
            "application/xhtml+xml",
        ):
            self._enqueue_links(result, depth)

    def _enqueue_links(self, result: FetchResult, depth: int) -> None:
        from urllib.parse import urljoin

        html = (result.body or b"").decode("utf-8", errors="replace")
        for href in extract_links(html):
            if href.startswith(("#", "mailto:", "javascript:", "tel:")):
                continue
            absolute = urljoin(result.final_url, href)
            scheme, host = parse_host(absolute)
            if scheme in ("http", "https") and host_allowed(host, self.policy.allowed_domains):
                self.frontier.push(absolute, depth=depth + 1)
