"""Crawl policy and SSRF protection (Phase 8, ADR 023).

`CrawlPolicy` is the typed, env-overridable safety surface: empty
allowlist, configurable User-Agent with a contact URL, politeness
rate, fetch limits. `check_host` is the SSRF gate every connection
passes - scheme allowlisted, host allowlisted, and EVERY resolved
address public (IPv4 and IPv6), unless the explicit test-only
``allow_loopback`` flag is set (fake web server only). It runs again
after every redirect, so a public URL redirecting to a private one
is still refused.
"""

from __future__ import annotations

import ipaddress
import socket
from dataclasses import dataclass
from urllib.parse import urlsplit

__all__ = [
    "CrawlPolicy",
    "SsrfError",
    "check_host",
    "host_allowed",
    "is_public_address",
    "parse_host",
]

_DEFAULT_USER_AGENT = (
    "AtlasBot/0.1 (+https://github.com/habib-allahboukhtache-1/Atlas; "
    "contact: atlas-crawler@example.invalid)"
)


class SsrfError(ValueError):
    """A URL the crawler refuses to fetch (scheme, allowlist or address)."""


@dataclass(frozen=True, slots=True)
class CrawlPolicy:
    """Everything that keeps the crawler safe, typed and configurable."""

    allowed_domains: frozenset[str] = frozenset()
    """Explicit allowlist. EMPTY BY DEFAULT: nothing is crawled."""

    allow_loopback: bool = False
    """Test-only: lets the fake web server (127.0.0.1) be crawled."""

    user_agent: str = _DEFAULT_USER_AGENT
    requests_per_second: float = 1.0
    request_timeout: float = 10.0
    max_redirects: int = 5
    max_page_bytes: int = 2_000_000
    max_attempts: int = 3
    max_depth: int = 3
    max_pages: int = 100
    tombstone_after_failures: int = 3
    respect_robots: bool = True

    def __post_init__(self) -> None:
        if self.requests_per_second <= 0:
            raise ValueError("requests_per_second must be positive")
        if self.request_timeout <= 0:
            raise ValueError("request_timeout must be positive")
        if self.max_page_bytes <= 0:
            raise ValueError("max_page_bytes must be positive")
        for name in ("max_redirects", "max_attempts", "max_depth", "max_pages"):
            if getattr(self, name) < 0:
                raise ValueError(f"{name} must be >= 0")
        if "contact" not in self.user_agent and "+http" not in self.user_agent:
            raise ValueError("user_agent must include a contact URL (brief requirement)")


def parse_host(url: str) -> tuple[str, str]:
    """``(scheme, host)`` of ``url``, lowercased (host may be empty)."""
    parts = urlsplit(url)
    return parts.scheme.lower(), (parts.hostname or "").lower()


def host_allowed(host: str, allowed_domains: frozenset[str]) -> bool:
    """Exact host match against the allowlist (case-insensitive)."""
    return host.lower() in allowed_domains


def is_public_address(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    """True only for globally routable unicast addresses.

    Rejects loopback, private, link-local, multicast, reserved,
    unspecified (and IPv4-mapped IPv6 is unwrapped first so
    ``::ffff:127.0.0.1`` cannot sneak past).
    """
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return not (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_multicast
        or address.is_reserved
        or address.is_unspecified
    )


def check_host(
    host: str,
    *,
    allow_loopback: bool = False,
    resolver: object | None = None,
) -> tuple[str, ...]:
    """Resolve ``host`` and refuse unless every address is public.

    Returns the resolved address strings (for logging). Raises
    `SsrfError` for a non-resolvable host, or any private address.
    ``resolver`` is a test seam: a callable like
    ``socket.getaddrinfo`` returning ``(family, type, proto,
    canonname, sockaddr)`` tuples.
    """
    resolve = socket.getaddrinfo if resolver is None else resolver
    try:
        infos = resolve(host, None)  # type: ignore[operator]
    except OSError as error:
        raise SsrfError(f"cannot resolve host {host!r}: {error}") from error
    addresses = sorted({str(info[4][0]) for info in infos})
    if not addresses:
        raise SsrfError(f"host {host!r} resolved to no addresses")
    for text in addresses:
        address = ipaddress.ip_address(text)
        if allow_loopback and address.is_loopback:
            continue
        if not is_public_address(address):
            raise SsrfError(
                f"refusing {host!r}: resolves to non-public address {text} "
                "(private, loopback, link-local or reserved)"
            )
    return tuple(addresses)
