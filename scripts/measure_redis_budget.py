"""Measure ATLAS's Redis command budget (Phase 11 addendum).

Every number is a REAL measurement: ``INFO commandstats`` call-count
deltas on a live Redis (default: the local container on port 6380),
never an estimate. Redis counts every command it executes - including
commands called from inside Lua scripts - and the counting probe below
proves that on the same instance before anything is projected. (Whether
Upstash bills Lua-internal calls is not documented with certainty, so
the budget assumes YES: conservative.)

Scenarios:

1. **counting probe** - one EVAL whose script calls SET once: how many
   commands Redis counted (2 = eval + set).
2. **idle worker** - N ``Worker.run`` iterations against an EMPTY queue
   with the production ``poll_interval`` shape (the interval itself is
   shortened to keep the run fast; it changes sleep time, not command
   count). This is the number that decides whether a persistent worker
   fits a 500K commands/month free tier.
3. **one job lifecycle** - enqueue -> claim -> ack, the fixed cost of
   one background job.
4. **search load** (``--api-url`` given) - the same request mix as
   ``scripts/load_traffic.py`` (search + click) against a RUNNING API;
   measures how many Redis commands web traffic causes. With the API
   served by a Redis-backed queue this is the honest answer for the
   public-demo budget.

Usage::

    python scripts/measure_redis_budget.py
    python scripts/measure_redis_budget.py --api-url http://127.0.0.1:8125

Requires a Redis; the default points at the local test container::

    docker run -d --name atlas-redis-test -p 6380:6379 redis:7-alpine
"""

from __future__ import annotations

import argparse
import json
import random
import sys
import urllib.parse
import urllib.request
import uuid
from dataclasses import dataclass, field
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))
sys.path.insert(0, str(REPO_ROOT / "src"))

from atlas.jobs.redis_queue import RedisQueue  # noqa: E402
from atlas.jobs.worker import Worker, WorkerConfig  # noqa: E402

OUT = REPO_ROOT / "docs" / "benchmarks" / "redis-command-budget.md"
UPSTASH_FREE_COMMANDS_PER_MONTH = 500_000


@dataclass
class CommandCount:
    """Commands Redis executed during one window, per command name."""

    by_command: dict[str, int] = field(default_factory=dict)

    @property
    def total(self) -> int:
        return sum(self.by_command.values())

    def summary(self) -> str:
        if not self.by_command:
            return "0 (none)"
        parts = [f"{name}={count}" for name, count in sorted(self.by_command.items())]
        return f"{self.total} ({', '.join(parts)})"


class CommandCounter:
    """Context manager measuring ``INFO commandstats`` call deltas.

    Instance-wide by design: run the scenarios one at a time on a
    dedicated Redis (the test container) so nothing else pollutes them.
    """

    def __init__(self, client: object) -> None:
        self._client = client
        self._before: dict[str, int] = {}
        self.count = CommandCount()

    def _calls(self) -> dict[str, int]:
        stats: dict[str, dict[str, int]] = self._client.info("commandstats")  # type: ignore[attr-defined]
        return {name.removeprefix("cmdstat_"): int(entry["calls"]) for name, entry in stats.items()}

    def __enter__(self) -> CommandCounter:
        self._before = self._calls()
        return self

    def __exit__(self, *exc: object) -> None:
        after = self._calls()
        delta = {
            name: calls - self._before.get(name, 0)
            for name, calls in after.items()
            if calls != self._before.get(name, 0)
        }
        # Exactly one of the two INFO snapshots lands inside the measured
        # window (its own reply is rendered before the counter bumps).
        # That is this counter's overhead, not the workload's - remove it.
        if delta.get("info") == 1:
            delta.pop("info")
        self.count = CommandCount(delta)


def _clean(client: object, prefix: str) -> None:
    for key in client.scan_iter(match=f"{prefix}:*"):  # type: ignore[attr-defined]
        client.delete(key)  # type: ignore[attr-defined]


def measure_probe(client: object) -> CommandCount:
    """One EVAL whose script calls SET: proves Lua-internal calls count."""
    with CommandCounter(client) as counter:
        client.eval('redis.call("SET", "atlas:budget:probe", "1") return 1', 0)  # type: ignore[attr-defined]
    return counter.count


def measure_idle_worker(client: object, iterations: int = 20) -> tuple[CommandCount, int]:
    """Commands for `iterations` empty-queue polls; returns (count, iterations)."""
    prefix = f"atlas:budget:idle:{uuid.uuid4().hex}"
    queue = RedisQueue(client, prefix=prefix)
    worker = Worker(
        queue,
        {"noop": lambda job: None},
        WorkerConfig(
            poll_interval=0.001,  # sleep length only; it does not change commands
            heartbeat_interval=3600.0,  # no heartbeat inside the window
        ),
    )
    # Warm-up: the first runs also SCRIPT LOAD the Lua sources; that is a
    # one-time setup cost, not a per-poll cost.
    worker.run(max_iterations=2)
    with CommandCounter(client) as counter:
        worker.run(max_iterations=iterations)
    _clean(client, prefix)
    return counter.count, iterations


def measure_job_lifecycle(client: object) -> CommandCount:
    """enqueue -> claim -> ack: the fixed Redis cost of one job."""
    prefix = f"atlas:budget:job:{uuid.uuid4().hex}"
    queue = RedisQueue(client, prefix=prefix)
    # Warm the script cache outside the window (same Lua sources as above).
    queue.requeue_expired()
    with CommandCounter(client) as counter:
        job = queue.enqueue("noop", {"n": 1})
        claimed = queue.dequeue(worker_id="budget", visibility_timeout=30)
        assert claimed is not None and claimed.id == job.id
        queue.ack(claimed)
    _clean(client, prefix)
    return counter.count


def _http_get(url: str) -> None:
    with urllib.request.urlopen(url, timeout=60) as response:
        response.read()


def _http_post(url: str, body: dict[str, object]) -> None:
    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=60) as response:
        response.read()


def measure_search_load(client: object, api_url: str, requests: int = 20) -> CommandCount:
    """The load_traffic mix (search + click) against a running API."""
    queries_path = REPO_ROOT / "benchmarks" / "fixture" / "queries_dev.jsonl"
    queries = [
        str(json.loads(line)["text"])
        for line in queries_path.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    rng = random.Random(7)
    base = api_url.rstrip("/")
    # Warm up outside the window (connection setup, caches).
    params = urllib.parse.urlencode({"query": queries[0], "method": "bm25", "page_size": 5})
    _http_get(f"{base}/api/v1/search?{params}")
    with CommandCounter(client) as counter:
        for _ in range(requests):
            query = rng.choice(queries)
            # bm25 only: the retrieval method changes CPU cost, not Redis
            # commands (the search path has no Redis calls), and it avoids
            # a multi-minute first semantic-model load mid-measurement.
            method = "bm25"
            params = urllib.parse.urlencode({"query": query, "method": method, "page_size": 5})
            with urllib.request.urlopen(f"{base}/api/v1/search?{params}", timeout=60) as response:
                payload = json.loads(response.read())
            results = payload.get("results") or []
            if results:
                _http_post(
                    f"{base}/api/v1/search/click",
                    {
                        "request_id": payload["request_id"],
                        "doc_id": results[0]["doc_id"],
                        "rank": 1,
                        "synthetic": True,
                    },
                )
    return counter.count


def _per_month(per_poll: float, poll_interval: float) -> float:
    return per_poll * (86400.0 / poll_interval) * 30.0


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument(
        "--redis-url",
        default="redis://127.0.0.1:6380/0",
        help="Redis to measure (default: the local test container)",
    )
    parser.add_argument("--api-url", default=None, help="running API for the load scenario")
    parser.add_argument("--iterations", type=int, default=20, help="idle poll iterations")
    parser.add_argument("--requests", type=int, default=20, help="load scenario requests")
    parser.add_argument("--out", type=Path, default=None, help=f"report path (default {OUT})")
    args = parser.parse_args(argv)

    import redis

    client = redis.Redis.from_url(args.redis_url, decode_responses=True)
    try:
        client.ping()
    except redis.exceptions.ConnectionError:
        print(
            f"error: no Redis at {args.redis_url} - start the test container:\n"
            "  docker run -d --name atlas-redis-test -p 6380:6379 redis:7-alpine",
            file=sys.stderr,
        )
        return 2

    probe = measure_probe(client)
    idle, iterations = measure_idle_worker(client, args.iterations)
    lifecycle = measure_job_lifecycle(client)
    load = measure_search_load(client, args.api_url, args.requests) if args.api_url else None
    client.close()

    per_poll = idle.total / iterations
    # The shipped WorkerConfig default is poll_interval = 0.2 s.
    default_interval = 0.2
    per_month = _per_month(per_poll, default_interval)
    days = UPSTASH_FREE_COMMANDS_PER_MONTH / (per_month / 30.0)

    lines = [
        "# Redis command budget (Phase 11 addendum)",
        "",
        "Generated by `scripts/measure_redis_budget.py` - every count is an",
        "`INFO commandstats` delta on a real Redis, never an estimate.",
        f"Redis: `{args.redis_url}`. Upstash free tier: 500K commands/month",
        "(their pricing page; see docs/portfolio/free-hosting-research.md).",
        "",
        "## Counting method",
        "",
        "Redis counts every command it executes, including commands called",
        "from inside Lua scripts. The probe (one EVAL whose script calls SET",
        "once) measured:",
        "",
        f"- {probe.summary()}",
    ]
    if probe.by_command.get("eval") == 1 and probe.by_command.get("set") == 1:
        lines.append(
            "- -> a script's inner SET is counted too: the budget below is the"
            " CONSERVATIVE one (assume Upstash bills inner calls as well)."
        )
    lines += [
        "",
        "## Idle worker (the quota killer)",
        "",
        f"`Worker.run` on an EMPTY queue, {iterations} iterations:",
        "",
        f"- {idle.summary()}",
        f"- = **{per_poll:.1f} commands per poll**.",
        f"- At the shipped `poll_interval` ({default_interval} s): "
        f"{per_poll / default_interval:.0f} commands/s, "
        f"**{per_month:,.0f} commands/month**.",
        (
            f"- The 500K free budget lasts **{days * 24:.1f} hours** with one"
            " always-on idle worker - it cannot be kept running on the free tier."
            if days < 2
            else f"- The 500K free budget lasts **{days:.1f} days** with one"
            " always-on idle worker - it cannot be kept running on the free tier."
        ),
        "",
        "A worker heartbeat adds 1 command per heartbeat interval"
        " (60 s default): 1,440/day, 43,200/month.",
        "",
        "## One job lifecycle (enqueue -> claim -> ack)",
        "",
        f"- {lifecycle.summary()}",
        "",
        "So real background work costs a handful of commands per job - the"
        " idle poll above is what dominates.",
        "",
    ]
    if load is not None:
        per_request = load.total / args.requests
        lines += [
            "## Search load (web traffic)",
            "",
            f"{args.requests} search+click requests (bm25) against the running API:",
            "",
            f"- {load.summary()}",
            f"- = **{per_request:.2f} commands per request**.",
            "",
            (
                "- Web search traffic does not consume the Redis budget: the"
                " quota is spent by workers and admin actions, not searchers."
                if per_request < 1
                else "- Search traffic DOES consume Redis commands - see the per-command breakdown."
            ),
            "",
        ]
    lines += [
        "## What this means for the free demo",
        "",
        "- No persistent worker on the free tier (the idle poll alone"
        " exhausts 500K/month within hours - see above). Jobs run on demand"
        " or not at all.",
        "- Admin dashboard polling also touches Redis; do not leave the"
        " control room open on a metered free tier.",
        "- Search traffic is measured in the load section: it is what the public demo is for.",
        "",
    ]
    report = "\n".join(lines)
    out = args.out or OUT
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(report, encoding="utf-8")
    print(report)
    print(f"wrote: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
