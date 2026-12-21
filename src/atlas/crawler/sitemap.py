"""Sitemap parsing (Phase 8, ADR 023): urlset and sitemapindex.

Handles plain XML and gzip-compressed sitemaps (by magic bytes, the
de-facto format). Only ``<loc>`` values matter to the crawler - the
optional lastmod/changefreq/priority hints are ignored in v1
(depth+priority in the frontier decide crawl order).
"""

from __future__ import annotations

import gzip
import xml.etree.ElementTree as ET
from dataclasses import dataclass

__all__ = ["Sitemap", "parse_sitemap"]

_GZIP_MAGIC = b"\x1f\x8b"


@dataclass(frozen=True, slots=True)
class Sitemap:
    """Parsed sitemap: page URLs and/or child sitemap URLs."""

    urls: tuple[str, ...]
    sitemaps: tuple[str, ...]

    @property
    def is_index(self) -> bool:
        return bool(self.sitemaps)


def _local(tag: str) -> str:
    """Namespace-free tag name (sitemaps use a default namespace)."""
    return tag.rsplit("}", 1)[-1].lower()


def parse_sitemap(data: bytes) -> Sitemap:
    """Parse sitemap bytes into page URLs and child sitemap URLs.

    Raises ``ValueError`` for non-XML or unrecognizable documents -
    callers record the failure instead of guessing.
    """
    if data[:2] == _GZIP_MAGIC:
        try:
            data = gzip.decompress(data)
        except OSError as error:
            raise ValueError(f"corrupt gzip sitemap: {error}") from error
    try:
        root = ET.fromstring(data)
    except ET.ParseError as error:
        raise ValueError(f"invalid sitemap XML: {error}") from error

    urls: list[str] = []
    sitemaps: list[str] = []
    kind = _local(root.tag)
    if kind not in ("urlset", "sitemapindex"):
        raise ValueError(f"not a sitemap (root element <{kind}>)")
    for child in root:
        child_kind = _local(child.tag)
        for entry in child:
            if _local(entry.tag) == "loc" and entry.text and entry.text.strip():
                if child_kind == "url":
                    urls.append(entry.text.strip())
                elif child_kind == "sitemap":
                    sitemaps.append(entry.text.strip())
    return Sitemap(urls=tuple(urls), sitemaps=tuple(sitemaps))
