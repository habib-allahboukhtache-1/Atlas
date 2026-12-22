"""End-to-end smoke check against a RUNNING deployment (Phase 11 addendum).

Tolerates cold starts: the free hosting the public demo uses sleeps when
idle, so every check retries within a time budget instead of failing on
the first refused connection.

Checks (in order):

1. ``GET /health`` answers 200 (the process is alive) - retried for the
   whole ``--cold-start-timeout`` budget while the Space wakes.
2. ``GET /ready`` answers 200 (the document store and index are usable;
   a scale-to-zero database wakes here) - retried for
   ``--ready-timeout`` seconds.
3. A public search answers 200 with the documented result envelope.
4. Admin routes refuse an unauthenticated caller (401; 503
   ``admin_disabled`` is accepted and said out loud, for a deployment
   with no tokens configured).
5. Demo mode makes writes 403: only checked when a token is supplied
   (``--admin-token`` / ``SMOKE_ADMIN_TOKEN``) AND ``/admin/config``
   reports ``demo.mode`` - the token is used to READ the mode and to
   attempt one write, which demo mode refuses before anything is
   enqueued. On a non-demo deployment this check is skipped, never
   destructive.

Usage::

    python scripts/smoke.py --url http://127.0.0.1:8000
    python scripts/smoke.py --url https://your-space.hf.space \
        --admin-token "$SMOKE_ADMIN_TOKEN"

Exit code 0 when every check passed, 1 otherwise.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from typing import Any

DEFAULT_QUERY = "telescope"


@dataclass(frozen=True)
class Check:
    """One named check with its outcome and a human-readable detail."""

    name: str
    ok: bool
    detail: str


def _request(
    url: str,
    *,
    timeout: float,
    method: str = "GET",
    token: str | None = None,
    json_body: dict[str, object] | None = None,
) -> tuple[int, Any, float]:
    """Perform one HTTP request; returns (status, parsed JSON or None, seconds).

    HTTP errors are responses too (401/403/503 carry the error body), so
    they come back as a status instead of raising. Network errors raise
    ``OSError`` for the caller to decide (retry or fail).
    """
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    data = None
    if json_body is not None:
        data = json.dumps(json_body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, headers=headers, method=method, data=data)
    started = time.perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            status = response.status
            raw = response.read()
    except urllib.error.HTTPError as error:
        status = error.code
        raw = error.read()
    elapsed = time.perf_counter() - started
    try:
        body = json.loads(raw) if raw else None
    except ValueError:
        body = None
    return status, body, elapsed


def _wait_for(
    url: str,
    *,
    timeout: float,
    per_request: float,
    label: str,
    accept: tuple[int, ...] = (200,),
) -> tuple[int, Any, float] | None:
    """Poll ``url`` until it answers an accepted status or the budget ends."""
    deadline = time.monotonic() + timeout
    attempt = 0
    last_error = "no attempt made"
    started = time.monotonic()
    while time.monotonic() < deadline:
        attempt += 1
        try:
            status, body, elapsed = _request(url, timeout=per_request)
        except OSError as error:  # refused, timed out, DNS...
            last_error = f"{type(error).__name__}: {error}"
        else:
            if status in accept:
                waited = time.monotonic() - started
                if attempt > 1:
                    print(f"  {label}: up after {waited:.1f}s ({attempt} attempts)")
                return status, body, elapsed
            last_error = f"HTTP {status}"
        if attempt == 1:
            print(f"  {label}: not up yet - retrying for up to {timeout:.0f}s (cold start)")
        time.sleep(min(2.0 * attempt, 5.0, max(deadline - time.monotonic(), 0.0)))
    print(f"  {label}: gave up after {timeout:.0f}s - {last_error}")
    return None


def _search_url(base: str, query: str) -> str:
    params = urllib.parse.urlencode({"query": query, "page_size": 5})
    return f"{base}/api/v1/search?{params}"


def _check_health(base: str, args: argparse.Namespace) -> Check:
    result = _wait_for(
        f"{base}/api/v1/health",
        timeout=args.cold_start_timeout,
        per_request=args.timeout,
        label="health",
    )
    if result is None:
        return Check("health", False, "did not answer within the cold-start budget")
    status, _body, elapsed = result
    return Check("health", status == 200, f"HTTP {status} in {elapsed * 1000:.0f} ms")


def _check_ready(base: str, args: argparse.Namespace) -> Check:
    result = _wait_for(
        f"{base}/api/v1/ready",
        timeout=args.ready_timeout,
        per_request=args.timeout,
        label="ready",
    )
    if result is None:
        return Check("ready", False, "did not become ready (dependencies down?)")
    status, body, elapsed = result
    detail = f"HTTP {status} in {elapsed * 1000:.0f} ms"
    if status != 200 and isinstance(body, dict):
        dependencies = body.get("dependencies", {})
        detail += f" dependencies={json.dumps(dependencies)[:300]}"
    return Check("ready", status == 200, detail)


def _check_search(base: str, args: argparse.Namespace) -> Check:
    try:
        status, body, elapsed = _request(_search_url(base, args.query), timeout=args.timeout)
    except OSError as error:
        return Check("search", False, f"{type(error).__name__}: {error}")
    if status != 200 or not isinstance(body, dict):
        return Check("search", False, f"HTTP {status}")
    results = body.get("results")
    total = body.get("total")
    ok = isinstance(results, list) and isinstance(total, int)
    return Check(
        "search",
        ok,
        f"HTTP 200, total={total}, results={len(results) if isinstance(results, list) else 'n/a'}"
        f" in {elapsed * 1000:.0f} ms",
    )


def _check_admin_unauthorized(base: str, args: argparse.Namespace) -> Check:
    url = f"{base}/api/v1/admin/index/status"
    try:
        status, body, _elapsed = _request(url, timeout=args.timeout)
    except OSError as error:
        return Check("admin requires auth", False, f"{type(error).__name__}: {error}")
    code = body.get("code") if isinstance(body, dict) else None
    if status == 401:
        return Check("admin requires auth", True, "HTTP 401 without a token")
    if status == 503 and code == "admin_disabled":
        return Check(
            "admin requires auth",
            True,
            "HTTP 503 admin_disabled (no admin tokens configured - closed, not open)",
        )
    return Check("admin requires auth", False, f"HTTP {status} (code={code}) without a token")


def _check_demo_write_refused(base: str, args: argparse.Namespace) -> Check:
    """Demo mode refuses writes - verified from the real config, then a probe."""
    if not args.admin_token:
        return Check(
            "demo write refused",
            True,
            "skipped (no --admin-token / SMOKE_ADMIN_TOKEN)",
        )
    try:
        status, body, _elapsed = _request(
            f"{base}/api/v1/admin/config", timeout=args.timeout, token=args.admin_token
        )
    except OSError as error:
        return Check("demo write refused", False, f"{type(error).__name__}: {error}")
    if status != 200 or not isinstance(body, dict):
        return Check("demo write refused", False, f"admin config HTTP {status} with the token")
    settings = body.get("settings")
    demo = settings.get("demo") if isinstance(settings, dict) else None
    if not (isinstance(demo, dict) and demo.get("mode") is True):
        return Check(
            "demo write refused",
            True,
            "skipped (demo.mode is off; the write probe would be destructive)",
        )
    try:
        status, write_body, _elapsed = _request(
            f"{base}/api/v1/admin/crawl",
            timeout=args.timeout,
            method="POST",
            token=args.admin_token,
            # Valid body so FastAPI's validation passes and the DEMO guard
            # (not the schema) is what answers - demo mode refuses before
            # anything is enqueued.
            json_body={"seed_urls": ["http://127.0.0.1/"], "max_pages": 1},
        )
    except OSError as error:
        return Check("demo write refused", False, f"{type(error).__name__}: {error}")
    code = write_body.get("code") if isinstance(write_body, dict) else None
    ok = status == 403
    return Check(
        "demo write refused",
        ok,
        f"HTTP {status} (code={code}) on POST /admin/crawl in demo mode",
    )


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--url",
        default="http://127.0.0.1:8000",
        help="base URL of a running ATLAS API (default: %(default)s)",
    )
    parser.add_argument("--query", default=DEFAULT_QUERY, help="public search query")
    parser.add_argument("--timeout", type=float, default=30.0, help="per-request seconds")
    parser.add_argument(
        "--cold-start-timeout",
        type=float,
        default=300.0,
        help="seconds to wait for /health while free hosting wakes (default: %(default)s)",
    )
    parser.add_argument(
        "--ready-timeout",
        type=float,
        default=120.0,
        help="seconds to wait for /ready after health (database wake-up)",
    )
    parser.add_argument(
        "--admin-token",
        default=None,
        help="optional read-only/demo admin token (or SMOKE_ADMIN_TOKEN) for the demo check",
    )
    args = parser.parse_args(argv)
    args.url = args.url.rstrip("/")
    if args.admin_token is None:
        import os

        args.admin_token = os.environ.get("SMOKE_ADMIN_TOKEN")

    print(f"smoke: {args.url}")
    health = _check_health(args.url, args)
    checks = [health]
    if health.ok:
        checks += [
            _check_ready(args.url, args),
            _check_search(args.url, args),
            _check_admin_unauthorized(args.url, args),
            _check_demo_write_refused(args.url, args),
        ]
    else:
        # Nothing else can pass if the process never answered: do not
        # wait out every remaining budget to say so.
        checks += [
            Check(name, False, "not attempted (health never answered)")
            for name in ("ready", "search", "admin requires auth", "demo write refused")
        ]
    for check in checks:
        print(f"  [{'PASS' if check.ok else 'FAIL'}] {check.name}: {check.detail}")
    failed = [check.name for check in checks if not check.ok]
    if failed:
        print(f"smoke FAILED: {', '.join(failed)}")
        return 1
    print("smoke passed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
