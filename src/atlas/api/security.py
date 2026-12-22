"""Security middleware (Phase 10, S4): rate limiting + secure headers.

`RateLimitMiddleware` - a sliding-window limiter per client key
(client address; the bearer token's hash when present, so one abusive
token is limited even behind NAT). Configurable and **off by default**
(ADR 028): a public deployment turns it on
(``ATLAS_API__RATE_LIMIT__ENABLED=true``) with its own budget. A
limited request gets ``429`` with the standard ``{detail, code}``
body, a ``Retry-After`` header and ``X-RateLimit-*`` headers.

`SecureHeadersMiddleware` - conservative headers on every response:
``X-Content-Type-Options: nosniff``, ``X-Frame-Options: DENY``,
``Referrer-Policy: no-referrer``, ``Cross-Origin-Opener-Policy:
same-origin`` and a restrictive ``Content-Security-Policy`` suitable
for a JSON API (the frontend is a separate origin with its own
headers).

Honest caveat, documented in docs/security.md: behind a reverse
proxy, ``request.client`` is the proxy unless the proxy is configured
to forward the real address - the deployment guide covers it.
"""

from __future__ import annotations

import hashlib
import threading
import time
from collections import defaultdict, deque
from typing import TYPE_CHECKING, ClassVar

from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from fastapi import Request, Response

    from atlas.config import RateLimitSettings

__all__ = ["RateLimitMiddleware", "SecureHeadersMiddleware", "SlidingWindowLimiter"]


class SlidingWindowLimiter:
    """Thread-safe sliding-window counter: at most N hits per window."""

    def __init__(self, limit: int, window_seconds: float, max_keys: int = 10_000) -> None:
        if limit < 1 or window_seconds <= 0:
            raise ValueError("limit and window must be positive")
        self._limit = limit
        self._window = window_seconds
        self._max_keys = max_keys
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def hit(self, key: str, *, now: float | None = None) -> tuple[bool, int, float]:
        """Record one hit; returns (allowed, remaining, retry_after_s)."""
        moment = time.monotonic() if now is None else now
        with self._lock:
            window = self._hits[key]
            while window and moment - window[0] >= self._window:
                window.popleft()
            if len(window) >= self._limit:
                retry = self._window - (moment - window[0])
                return False, 0, max(retry, 0.0)
            window.append(moment)
            # Bound memory: evict empty buckets once the map grows.
            if len(self._hits) > self._max_keys:
                for stale in [k for k, v in self._hits.items() if not v]:
                    del self._hits[stale]
            return True, self._limit - len(window), 0.0


class RateLimitMiddleware(BaseHTTPMiddleware):
    """Apply the configured sliding-window limit to every request."""

    def __init__(self, app: object, settings: RateLimitSettings) -> None:
        super().__init__(app)  # type: ignore[arg-type]
        self._settings = settings
        self._limiter = SlidingWindowLimiter(
            limit=settings.requests_per_window,
            window_seconds=settings.window_seconds,
        )

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        if not self._settings.enabled:
            return await call_next(request)
        key = self._client_key(request)
        allowed, remaining, retry_after = self._limiter.hit(key)
        if not allowed:
            return JSONResponse(
                status_code=429,
                content={
                    "detail": "rate limit exceeded; slow down",
                    "code": "rate_limited",
                },
                headers={
                    "Retry-After": f"{retry_after:.1f}",
                    "X-RateLimit-Remaining": "0",
                },
            )
        response = await call_next(request)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
        return response

    @staticmethod
    def _client_key(request: Request) -> str:
        authorization = request.headers.get("authorization")
        if authorization:
            # One abusive token is one key, whatever address it comes from.
            return "token:" + hashlib.sha256(authorization.encode()).hexdigest()[:16]
        host = request.client.host if request.client else "unknown"
        return f"host:{host}"


class SecureHeadersMiddleware(BaseHTTPMiddleware):
    """Conservative security headers on every response."""

    _HEADERS: ClassVar[dict[str, str]] = {
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    }

    async def dispatch(
        self, request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        for name, value in self._HEADERS.items():
            response.headers.setdefault(name, value)
        return response
