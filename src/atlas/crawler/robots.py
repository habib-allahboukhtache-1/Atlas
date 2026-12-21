"""robots.txt parsing and per-host caching (Phase 8, ADR 023).

The common subset, correctly ordered:

- groups start at ``User-agent`` lines; consecutive user-agent lines
  share one group;
- our group is the one matching our UA token (``atlasbot``) case-
  insensitively, else ``*``;
- ``Disallow``/``Allow``: longest matching path prefix wins, and
  ``Allow`` wins ties (Google's convention);
- ``Crawl-delay``: seconds between requests to the host;
- unknown directives are ignored; comments stripped.

Fetch outcomes (ADR 023): 2xx -> parse; 404 (and other 4xx except
401/403) -> allow everything; 401/403 -> disallow everything
(conservative); 5xx/timeout/network -> allow everything but keep the
default politeness delay. Cached per host with a TTL.
"""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from atlas.crawler.fetch import Fetcher

__all__ = ["RobotsCache", "RobotsRules"]

# Our stable robots token (matched case-insensitively inside the UA).
ROBOTS_TOKEN = "atlasbot"


@dataclass(frozen=True, slots=True)
class RobotsRules:
    """One host's effective robots rules."""

    disallow: tuple[str, ...] = ()
    allow: tuple[str, ...] = ()
    crawl_delay: float | None = None
    blocked_all: bool = False

    def can_fetch(self, path: str) -> bool:
        """Longest-match Allow/Disallow with Allow winning ties."""
        if self.blocked_all:
            return False
        if not path:
            path = "/"
        best_len = -1
        allowed = True
        for prefix in self.disallow:
            if prefix and path.startswith(prefix) and len(prefix) > best_len:
                best_len, allowed = len(prefix), False
        for prefix in self.allow:
            if prefix and path.startswith(prefix) and len(prefix) >= best_len:
                best_len, allowed = len(prefix), True
        return allowed


def parse_robots(text: str, user_agent: str = ROBOTS_TOKEN) -> RobotsRules:
    """Parse robots.txt for ``user_agent`` (see module docstring)."""
    token = user_agent.lower()
    groups: list[tuple[list[str], list[str], list[str], float | None]] = []
    agents: list[str] = []
    disallow: list[str] = []
    allow: list[str] = []
    delay: float | None = None
    in_rules = False

    def flush() -> None:
        nonlocal agents, disallow, allow, delay, in_rules
        if agents:
            groups.append((agents, disallow, allow, delay))
        agents, disallow, allow, delay, in_rules = [], [], [], None, False

    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or ":" not in line:
            continue
        key, _, value = line.partition(":")
        key = key.strip().lower()
        value = value.strip()
        if key == "user-agent":
            if in_rules:
                flush()
            agents = [*agents, value.lower()]
        elif key in ("disallow", "allow", "crawl-delay"):
            in_rules = True
            if key == "disallow" and value:
                disallow = [*disallow, value]
            elif key == "allow" and value:
                allow = [*allow, value]
            elif key == "crawl-delay":
                try:
                    parsed = float(value)
                except ValueError:
                    parsed = None
                if parsed is not None and parsed >= 0:
                    delay = parsed
    flush()

    specific = [g for g in groups if token in [a for a in g[0] if a != "*"]]
    chosen = specific if specific else [g for g in groups if "*" in g[0]]
    merged_disallow = tuple(p for g in chosen for p in g[1])
    merged_allow = tuple(p for g in chosen for p in g[2])
    delays = [g[3] for g in chosen if g[3] is not None]
    return RobotsRules(
        disallow=merged_disallow,
        allow=merged_allow,
        crawl_delay=max(delays) if delays else None,
    )


@dataclass(slots=True)
class RobotsCache:
    """Per-host robots rules, fetched at most once per TTL."""

    fetcher: Fetcher
    ttl_seconds: float = 3600.0
    _rules: dict[str, RobotsRules] = field(default_factory=dict)
    _fetched_at: dict[str, float] = field(default_factory=dict)

    def rules_for(self, origin: str) -> RobotsRules:
        """Rules for ``origin`` (scheme://host[:port]), cached."""
        cached = self._rules.get(origin)
        now = time.monotonic()
        if cached is not None and now - self._fetched_at.get(origin, 0.0) < self.ttl_seconds:
            return cached
        rules = self._fetch(origin)
        self._rules[origin] = rules
        self._fetched_at[origin] = now
        return rules

    def _fetch(self, origin: str) -> RobotsRules:
        try:
            result = self.fetcher.fetch(f"{origin}/robots.txt", accept="text/plain")
        except Exception:
            return RobotsRules()
        if result.status in (401, 403):
            return RobotsRules(blocked_all=True)
        if result.status != 200 or result.body is None:
            return RobotsRules()
        return parse_robots(result.body.decode("utf-8", errors="replace"))
