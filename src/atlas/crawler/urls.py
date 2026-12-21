"""URL canonicalization for the crawler (Phase 8, ADR 023).

One canonical form per logical URL, so the frontier's duplicate
detection compares apples to apples:

- scheme and host lowercased;
- default ports dropped (80 http, 443 https);
- fragments dropped (they never reach the server);
- query parameters sorted by (key, value); known tracking
  parameters (``utm_*``, ``fbclid``, ``gclid``, ...) dropped;
- duplicate slashes collapsed; empty path becomes ``/``;
- a non-root trailing slash is stripped (``/about/`` == ``/about``) -
  a deliberate trade-off: servers may distinguish them, but crawling
  both doubles work for almost always identical content (recorded in
  ADR 023).

Non-http(s) schemes are returned unchanged-but-lowercased so the
fetch layer can refuse them with a clear SSRF error (canonicalization
never silently hides a dangerous URL).
"""

from __future__ import annotations

import re
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

__all__ = ["canonicalize_url", "is_tracking_param"]

_TRACKING_EXACT = {
    "fbclid",
    "gclid",
    "dclid",
    "msclkid",
    "mc_cid",
    "mc_eid",
    "igshid",
    "yclid",
}
_TRACKING_PREFIXES = ("utm_",)


def is_tracking_param(name: str) -> bool:
    """True for analytics parameters that never change the resource."""
    lowered = name.lower()
    return lowered in _TRACKING_EXACT or lowered.startswith(_TRACKING_PREFIXES)


def canonicalize_url(url: str) -> str:
    """The canonical form of ``url`` (see the module docstring)."""
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if scheme not in ("http", "https"):
        # Keep everything visible for the fetch layer's refusal.
        return urlunsplit((scheme, parts.netloc.lower(), parts.path, parts.query, ""))

    netloc = host
    if (
        port is not None
        and not (scheme == "http" and port == 80)
        and not (scheme == "https" and port == 443)
    ):
        netloc = f"{host}:{port}"

    path = re.sub(r"/{2,}", "/", parts.path)
    if not path:
        path = "/"
    if len(path) > 1 and path.endswith("/"):
        path = path.rstrip("/")

    query_pairs = sorted(
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if not is_tracking_param(key)
    )
    return urlunsplit((scheme, netloc, path, urlencode(query_pairs), ""))
