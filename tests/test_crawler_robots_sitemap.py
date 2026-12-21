"""robots.txt and sitemap parsing tests (Phase 8, ADR 023)."""

from __future__ import annotations

import gzip

import pytest

from atlas.crawler.robots import RobotsRules, parse_robots
from atlas.crawler.sitemap import parse_sitemap

ROBOTS = """\
# a comment
User-agent: *
Disallow: /private
Allow: /private/public.html
Crawl-delay: 0.5

User-agent: AtlasBot
Disallow: /bot-only
"""

WILDCARD_ONLY = """\
# a comment
User-agent: *
Disallow: /private
Allow: /private/public.html
Crawl-delay: 0.5
"""


def test_wildcard_group_and_longest_match() -> None:
    rules = parse_robots(WILDCARD_ONLY)
    assert rules.can_fetch("/") is True
    assert rules.can_fetch("/private/secret.html") is False
    # Allow is longer than Disallow -> allowed.
    assert rules.can_fetch("/private/public.html") is True
    assert rules.can_fetch("/private/other.html") is False


def test_our_group_is_preferred_over_wildcard() -> None:
    rules = parse_robots(ROBOTS)
    assert rules.can_fetch("/bot-only/x") is False
    # The AtlasBot group does not disallow /private: only its own rules apply.
    assert rules.can_fetch("/private/secret.html") is True


def test_crawl_delay_parsed_from_matching_group() -> None:
    # Group precedence is all-or-nothing: our own AtlasBot group exists,
    # so the wildcard group's crawl-delay does NOT apply (standard read).
    assert parse_robots(ROBOTS).crawl_delay is None
    assert parse_robots("User-agent: *\nDisallow:\nCrawl-delay: 0.5\n").crawl_delay == 0.5
    assert parse_robots("User-agent: AtlasBot\nCrawl-delay: 2\n").crawl_delay == 2.0
    assert parse_robots("User-agent: *\nCrawl-delay: nope\n").crawl_delay is None


def test_allow_wins_ties_and_empty_disallow_allows_all() -> None:
    rules = parse_robots("User-agent: *\nDisallow: /same\nAllow: /same\n")
    assert rules.can_fetch("/same/x") is True
    assert parse_robots("User-agent: *\nDisallow:\n").can_fetch("/anything") is True


def test_blocked_all_rules() -> None:
    assert RobotsRules(blocked_all=True).can_fetch("/") is False


def test_consecutive_user_agents_share_a_group() -> None:
    rules = parse_robots("User-agent: a\nUser-agent: AtlasBot\nDisallow: /x\n")
    assert rules.can_fetch("/x/1") is False


def test_sitemap_urlset_and_index() -> None:
    urlset = (
        b'<?xml version="1.0"?><urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        b"<url><loc>http://e.com/a</loc></url><url><loc>http://e.com/b</loc></url></urlset>"
    )
    parsed = parse_sitemap(urlset)
    assert parsed.urls == ("http://e.com/a", "http://e.com/b")
    assert parsed.sitemaps == () and not parsed.is_index

    index = (
        b'<?xml version="1.0"?><sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
        b"<sitemap><loc>http://e.com/s1.xml</loc></sitemap></sitemapindex>"
    )
    parsed_index = parse_sitemap(index)
    assert parsed_index.sitemaps == ("http://e.com/s1.xml",)
    assert parsed_index.is_index


def test_sitemap_gzip_supported() -> None:
    raw = b"<urlset><url><loc>http://e.com/z</loc></url></urlset>"
    assert parse_sitemap(gzip.compress(raw)).urls == ("http://e.com/z",)


def test_sitemap_invalid_inputs_rejected() -> None:
    with pytest.raises(ValueError, match="invalid sitemap XML"):
        parse_sitemap(b"this is not xml")
    with pytest.raises(ValueError, match="not a sitemap"):
        parse_sitemap(b"<html><body/></html>")
    with pytest.raises(ValueError, match="corrupt gzip"):
        parse_sitemap(b"\x1f\x8bnot gzip")
