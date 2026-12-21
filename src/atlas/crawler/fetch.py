"""HTTP fetching with SSRF protection, limits and conditional requests.

(Phase 8, ADR 023.)

Every hop passes `check_host` again (scheme allowlist, domain
allowlist, every resolved address public) BEFORE connecting - a
public URL redirecting to ``http://127.0.0.1/`` is refused at the
redirect. Redirects are followed manually (urllib's automatic
redirects are disabled), so the hop count and each hop's URL are
ours. Responses are read with a hard byte cap; 5xx and network
failures retry with exponential backoff (sleep injectable for
tests); ETag/Last-Modified produce conditional requests whose 304
comes back as ``not_modified``.

The opener is injectable: fake-web-server tests use the real
urllib opener against loopback (allowed by the test policy flag);
nothing here ever bypasses the policy checks.
"""

from __future__ import annotations

import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Protocol, cast
from urllib.parse import urljoin, urlsplit

from atlas.crawler.policy import SsrfError, check_host, host_allowed, parse_host

if TYPE_CHECKING:
    from collections.abc import Callable

    from atlas.crawler.policy import CrawlPolicy

__all__ = ["FetchResult", "Fetcher"]

_ALLOWED_SCHEMES = ("http", "https")
_RETRYABLE_STATUS = (500, 502, 503, 504)


class _Readable(Protocol):
    """What _read_bounded needs: a byte stream (HTTPResponse or HTTPError)."""

    def read(self, amount: int | None = None) -> bytes: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """Hand redirects back to us instead of following them."""

    def redirect_request(  # type: ignore[no-untyped-def]
        self, req, fp, code, msg, headers, newurl
    ):
        return None


@dataclass(frozen=True, slots=True)
class FetchResult:
    """One completed fetch - final URL, status, headers, body."""

    requested_url: str
    final_url: str
    status: int
    headers: dict[str, str]
    body: bytes | None
    elapsed_s: float
    not_modified: bool = False
    etag: str | None = None
    last_modified: str | None = None

    @property
    def content_type(self) -> str:
        return self.headers.get("content-type", "").split(";")[0].strip().lower()


@dataclass(slots=True)
class Fetcher:
    """The crawler's only network access, bounded by `CrawlPolicy`.

    Politeness lives HERE, not in the crawl loop: every request - pages,
    robots.txt, sitemaps and every redirect hop - passes through
    `_throttle`, a per-origin clock enforcing
    ``max(1/requests_per_second, crawl_delay)``. Redirects are requests
    too; letting them bypass the rate limit would violate the politeness
    guarantee ADR 023 makes.
    """

    policy: CrawlPolicy
    sleep: Callable[[float], None] = time.sleep
    resolver: Callable[..., object] | None = None
    """Test seam for DNS (default: socket.getaddrinfo)."""
    _opener: urllib.request.OpenerDirector = field(init=False, repr=False)
    _last_request_at: dict[str, float] = field(default_factory=dict, repr=False)
    waits: list[float] = field(default_factory=list, repr=False)
    """Every politeness wait actually slept (tests assert on this)."""

    def __post_init__(self) -> None:
        self._opener = urllib.request.build_opener(_NoRedirect)

    def _throttle(self, origin: str, crawl_delay: float | None) -> None:
        """Enforce the per-origin interval before one request."""
        interval = max(1.0 / self.policy.requests_per_second, crawl_delay or 0.0)
        last = self._last_request_at.get(origin)
        wait = 0.0 if last is None else max(0.0, interval - (time.monotonic() - last))
        if wait > 0:
            self.waits.append(wait)
            self.sleep(wait)
        self._last_request_at[origin] = time.monotonic()

    def check_url(self, url: str) -> None:
        """Apply the scheme, allowlist and SSRF checks for ``url``."""
        scheme, host = parse_host(url)
        if scheme not in _ALLOWED_SCHEMES:
            raise SsrfError(f"refusing non-http(s) scheme {scheme!r} in {url!r}")
        if not host:
            raise SsrfError(f"refusing URL without a host: {url!r}")
        if not host_allowed(host, self.policy.allowed_domains):
            raise SsrfError(
                f"refusing {host!r}: not on the crawl allowlist "
                "(set ATLAS_CRAWL__ALLOWED_DOMAINS to permit a domain)"
            )
        check_host(host, allow_loopback=self.policy.allow_loopback, resolver=self.resolver)

    def fetch(
        self,
        url: str,
        *,
        etag: str | None = None,
        last_modified: str | None = None,
        accept: str = "text/html,application/xhtml+xml,text/plain,application/xml;q=0.9",
        crawl_delay: float | None = None,
    ) -> FetchResult:
        """Fetch ``url`` following redirects under the policy.

        Raises `SsrfError` for a refused URL, ``urllib.error.URLError``
        for network failures after retries, ``ValueError`` for oversized
        bodies.
        """
        started = time.perf_counter()
        current = url
        redirects = 0
        headers = {"User-Agent": self.policy.user_agent, "Accept": accept}
        if etag:
            headers["If-None-Match"] = etag
        if last_modified:
            headers["If-Modified-Since"] = last_modified

        while True:
            self.check_url(current)
            self._throttle(origin_of(current), crawl_delay)
            response = self._request_with_retries(current, headers)
            if 300 <= response.status < 400 and response.headers.get("location"):
                redirects += 1
                if redirects > self.policy.max_redirects:
                    raise ValueError(f"too many redirects (> {self.policy.max_redirects})")
                current = urljoin(current, response.headers["location"])
                continue
            body = response.body
            if body is not None:
                content_type = response.headers.get("content-type", "")
                if content_type and not _acceptable(content_type, accept):
                    raise ValueError(f"refusing content-type {content_type!r} for {current!r}")
            return FetchResult(
                requested_url=url,
                final_url=current,
                status=response.status,
                headers=response.headers,
                body=body,
                elapsed_s=time.perf_counter() - started,
                not_modified=response.status == 304,
                etag=response.headers.get("etag"),
                last_modified=response.headers.get("last-modified"),
            )

    def _request_with_retries(self, url: str, headers: dict[str, str]) -> FetchResult:
        last_error: Exception | None = None
        for attempt in range(1, self.policy.max_attempts + 1):
            try:
                result = self._request_once(url, headers)
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                last_error = error
                if attempt < self.policy.max_attempts:
                    # A retry is another request: politeness AND backoff.
                    self._throttle(origin_of(url), None)
                    self.sleep(min(8.0, 0.5 * 2 ** (attempt - 1)))
                continue
            if result.status in _RETRYABLE_STATUS and attempt < self.policy.max_attempts:
                self._throttle(origin_of(url), None)
                self.sleep(min(8.0, 0.5 * 2 ** (attempt - 1)))
                continue
            return result
        assert last_error is not None
        raise last_error

    def _request_once(self, url: str, headers: dict[str, str]) -> FetchResult:
        request = urllib.request.Request(url, headers=headers)
        try:
            with self._opener.open(request, timeout=self.policy.request_timeout) as raw:
                body = self._read_bounded(raw, url)
                return FetchResult(
                    requested_url=url,
                    final_url=url,
                    status=raw.status,
                    headers={k.lower(): v for k, v in raw.headers.items()},
                    body=body,
                    elapsed_s=0.0,
                )
        except urllib.error.HTTPError as error:
            # Redirects (handled by the caller), 304, 4xx, 5xx: a response,
            # not a transport failure.
            headers = {k.lower(): v for k, v in (error.headers or {}).items()}
            body = None
            if error.code not in (301, 302, 303, 307, 308, 304):
                try:
                    # HTTPError is file-like (has read) at runtime.
                    body = self._read_bounded(cast("_Readable", error), url)
                except ValueError:
                    body = None
            return FetchResult(
                requested_url=url,
                final_url=url,
                status=error.code,
                headers=headers,
                body=body,
                elapsed_s=0.0,
            )

    def _read_bounded(self, stream: _Readable, url: str) -> bytes:
        chunks: list[bytes] = []
        total = 0
        while True:
            piece = stream.read(65536)
            if not piece:
                break
            total += len(piece)
            if total > self.policy.max_page_bytes:
                raise ValueError(f"response for {url!r} exceeds {self.policy.max_page_bytes} bytes")
            chunks.append(piece)
        return b"".join(chunks)


def _acceptable(content_type: str, accept: str) -> bool:
    kind = content_type.split(";")[0].strip().lower()
    if not kind:
        return True
    wanted = [part.split(";")[0].strip().lower() for part in accept.split(",")]
    for item in wanted:
        if item == kind:
            return True
        if item.endswith("/*") and kind.startswith(item[:-1]):
            return True
        if item == "*/*":
            return True
    return False


def origin_of(url: str) -> str:
    """``scheme://host[:port]`` for robots/politeness keys."""
    parts = urlsplit(url)
    port = f":{parts.port}" if parts.port else ""
    return f"{parts.scheme}://{parts.hostname}{port}"
