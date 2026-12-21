"""Generate realistic search traffic against a RUNNING ATLAS API.

Every event this script causes is marked ``synthetic`` (the
``X-Atlas-Synthetic`` header on searches, the ``synthetic`` flag on
simulated clicks), and dashboards show an "includes synthetic
traffic" label - synthetic traffic is never presented as real users.

Configurable rate, duration, method mix and (clearly labeled) click
simulation; queries come from a benchmark's queries file.

Usage::

    python scripts/load_traffic.py --rate 2 --duration 30 \
        --methods bm25,hybrid --click-rate 0.2

Needs the API running (make dev) with an analytics event store wired
(the sample backend wires one automatically).
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]


def _load_queries(path: Path) -> list[str]:
    texts: list[str] = []
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line:
            texts.append(str(json.loads(line)["text"]))
    return texts


def _get(url: str, timeout: float = 60.0) -> dict[str, object]:
    request = urllib.request.Request(url, headers={"X-Atlas-Synthetic": "true"})
    with urllib.request.urlopen(request, timeout=timeout) as response:
        payload: dict[str, object] = json.loads(response.read())
        return payload


def _post_click(base: str, request_id: str, doc_id: str, rank: int) -> None:
    body = json.dumps(
        {"request_id": request_id, "doc_id": doc_id, "rank": rank, "synthetic": True}
    ).encode()
    request = urllib.request.Request(
        f"{base}/api/v1/search/click",
        data=body,
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=30) as _response:
        pass


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument(
        "--queries",
        type=Path,
        default=REPO_ROOT / "benchmarks" / "fixture" / "queries_dev.jsonl",
    )
    parser.add_argument("--rate", type=float, default=2.0, help="queries per second")
    parser.add_argument("--duration", type=float, default=20.0, help="seconds")
    parser.add_argument("--methods", default="bm25,hybrid", help="comma-separated method mix")
    parser.add_argument(
        "--click-rate",
        type=float,
        default=0.0,
        help="probability of a simulated click on the top result (labeled synthetic)",
    )
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args(argv)

    if args.rate <= 0 or args.duration <= 0:
        print("error: rate and duration must be positive", file=sys.stderr)
        return 2
    queries = _load_queries(args.queries)
    if not queries:
        print(f"error: no queries in {args.queries}", file=sys.stderr)
        return 2
    methods = [name.strip() for name in args.methods.split(",") if name.strip()]

    rng = random.Random(args.seed)
    sent = 0
    errors = 0
    clicks = 0
    started = time.perf_counter()
    interval = 1.0 / args.rate
    while time.perf_counter() - started < args.duration:
        target = started + sent * interval
        now = time.perf_counter()
        if target > now:
            time.sleep(target - now)
        query = rng.choice(queries)
        method = rng.choice(methods)
        params = urllib.parse.urlencode({"query": query, "method": method, "page_size": 10})
        try:
            payload = _get(f"{args.base_url}/api/v1/search?{params}")
            sent += 1
            raw_results = payload.get("results") or []
            results = raw_results if isinstance(raw_results, list) else []
            if args.click_rate > 0 and results and rng.random() < args.click_rate:
                top = results[0]
                assert isinstance(top, dict)
                _post_click(
                    args.base_url,
                    str(payload["request_id"]),
                    str(top["doc_id"]),
                    1,
                )
                clicks += 1
        except Exception as error:
            # A failed request is reported and the run continues.
            errors += 1
            print(f"request failed: {type(error).__name__}: {error}", file=sys.stderr)

    elapsed = time.perf_counter() - started
    print(
        f"load done: {sent} searches, {clicks} simulated clicks, {errors} errors "
        f"in {elapsed:.1f}s ({sent / elapsed:.2f} queries/s) - ALL SYNTHETIC"
    )
    return 0 if errors == 0 else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
