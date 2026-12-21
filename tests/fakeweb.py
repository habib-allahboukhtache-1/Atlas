"""A local fake web server for crawler tests (Phase 8, ADR 023).

NEVER a real website: a threaded HTTP server over the committed
fixtures in ``tests/fixtures/fakeweb/site/`` plus a few dynamic
endpoints (slow, error, redirect, big, binary). It records every
request (path + monotonic timestamp) so politeness and robots tests
can assert timing, and it speaks ETag/Last-Modified/304 so
conditional-request tests are real HTTP, not mocks.

The crawler's SSRF policy refuses loopback by default; tests that use
this server construct the policy with ``allow_loopback=True`` - and
the default refusal of 127.0.0.1 is itself tested.
"""

from __future__ import annotations

import hashlib
import threading
import time
from email.utils import formatdate
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import TYPE_CHECKING
from urllib.parse import parse_qs, unquote, urlparse

if TYPE_CHECKING:
    from collections.abc import Iterator

SITE_ROOT = Path(__file__).parent / "fixtures" / "fakeweb" / "site"

_CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".txt": "text/plain; charset=utf-8",
    ".xml": "application/xml",
    ".json": "application/json",
    ".bin": "application/octet-stream",
    ".gz": "application/xml",
}


class FakeSite:
    """Handle on one running fake site: base URL, request log, control."""

    def __init__(self, server: ThreadingHTTPServer) -> None:
        self._server = server
        self.requests: list[tuple[str, float]] = []
        self.lock = threading.Lock()
        self._thread = threading.Thread(target=server.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        address = self._server.server_address
        host = address[0]
        host = host.decode() if isinstance(host, bytes) else host
        return f"http://{host}:{int(address[1])}"

    def url(self, path: str) -> str:
        return f"{self.base_url}{path}"

    def record(self, path: str) -> None:
        with self.lock:
            self.requests.append((path, time.monotonic()))

    def request_paths(self) -> list[str]:
        with self.lock:
            return [path for path, _ in self.requests]

    def request_times(self, path: str) -> list[float]:
        with self.lock:
            return [moment for requested, moment in self.requests if requested == path]

    def __enter__(self) -> FakeSite:
        self._thread.start()
        return self

    def __exit__(self, *exc_info: object) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=5)


def start_fake_site(root: Path = SITE_ROOT) -> FakeSite:
    """Start the fake site on an ephemeral port (use as a context manager)."""

    class Handler(BaseHTTPRequestHandler):
        server_version = "FakeWeb/1.0"

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = unquote(parsed.path)
            self.server.site.record(path)  # type: ignore[attr-defined]
            if path == "/slow":
                ms = int(parse_qs(parsed.query).get("ms", ["200"])[0])
                time.sleep(ms / 1000.0)
                self._send_file("/index.html", root)
            elif path == "/error/500":
                self._send_body(500, b"boom", "text/plain")
            elif path == "/redirect":
                target = parse_qs(parsed.query).get("to", ["/"])[0]
                self.send_response(302)
                self.send_header("Location", target)
                self.end_headers()
            elif path == "/big":
                self._send_body(200, b"x" * 500_000, "text/html")
            else:
                self._send_file(path, root)

        def _send_file(self, path: str, root: Path) -> None:
            relative = path.lstrip("/") or "index.html"
            target = (root / relative).resolve()
            if not str(target).startswith(str(root.resolve())) or not target.is_file():
                self._send_body(404, b"not found", "text/plain")
                return
            data = target.read_bytes()
            etag = '"' + hashlib.sha1(data).hexdigest()[:16] + '"'
            last_modified = formatdate(target.stat().st_mtime, usegmt=True)
            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.end_headers()
                return
            suffix = target.suffix.lower()
            self._send_body(
                200,
                data,
                _CONTENT_TYPES.get(suffix, "application/octet-stream"),
                etag=etag,
                last_modified=last_modified,
            )

        def _send_body(
            self,
            status: int,
            data: bytes,
            content_type: str,
            *,
            etag: str | None = None,
            last_modified: str | None = None,
        ) -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            if etag:
                self.send_header("ETag", etag)
            if last_modified:
                self.send_header("Last-Modified", last_modified)
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_args: object) -> None:
            return None  # keep test output quiet

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    site = FakeSite(server)
    server.site = site  # type: ignore[attr-defined]
    return site


def site_requests(site: FakeSite) -> Iterator[tuple[str, float]]:
    """Snapshot iterator over recorded requests (path, monotonic time)."""
    with site.lock:
        return iter(list(site.requests))
