"""URL canonicalization tests (Phase 8, ADR 023)."""

from __future__ import annotations

import pytest

from atlas.crawler.urls import canonicalize_url, is_tracking_param


def test_scheme_host_case_and_default_ports() -> None:
    assert canonicalize_url("HTTP://Example.COM/Path") == "http://example.com/Path"
    assert canonicalize_url("http://example.com:80/a") == "http://example.com/a"
    assert canonicalize_url("https://example.com:443/a") == "https://example.com/a"
    assert canonicalize_url("http://example.com:8080/a") == "http://example.com:8080/a"


def test_fragments_dropped() -> None:
    assert canonicalize_url("http://example.com/a#section") == "http://example.com/a"


def test_query_sorted_and_tracking_removed() -> None:
    assert (
        canonicalize_url("http://example.com/p?b=2&a=1&utm_source=x&fbclid=y&gclid=z")
        == "http://example.com/p?a=1&b=2"
    )
    assert canonicalize_url("http://example.com/p?utm_medium=mail") == "http://example.com/p"


def test_tracking_param_classification() -> None:
    for name in ("utm_source", "UTM_Campaign", "fbclid", "gclid", "mc_cid"):
        assert is_tracking_param(name)
    for name in ("q", "page", "id", "sort"):
        assert not is_tracking_param(name)


def test_slashes_and_trailing_slash_policy() -> None:
    assert canonicalize_url("http://example.com//a///b") == "http://example.com/a/b"
    assert canonicalize_url("http://example.com/about/") == "http://example.com/about"
    assert canonicalize_url("http://example.com/") == "http://example.com/"
    assert canonicalize_url("http://example.com") == "http://example.com/"


def test_non_http_scheme_visible_but_lowercased() -> None:
    # Canonicalization never hides a dangerous URL from the fetcher.
    assert canonicalize_url("FILE:///etc/passwd").startswith("file:///")


def test_blank_values_kept_pairs_unique() -> None:
    assert canonicalize_url("http://e.com/?flag&x=1") == "http://e.com/?flag=&x=1"


@pytest.mark.parametrize("url", ["http://e.com/a", "https://e.com/a?b=1"])
def test_idempotent(url: str) -> None:
    once = canonicalize_url(url)
    assert canonicalize_url(once) == once
