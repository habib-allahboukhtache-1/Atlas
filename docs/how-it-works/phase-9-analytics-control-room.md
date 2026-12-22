# Phase 9, in plain language: every dashboard number is real

Phases 1-8 built the engine, the API and the workers. Phase 9 adds
the part that makes them *operable*: analytics you can trust, and a
control room that shows the system to itself. The rule for the whole
phase is one sentence: **every number, chart and table comes from
real system data** - no mock rows, no placeholder statistics, and an
empty state that says "no data yet" instead of inventing a curve.

## Events: what happened, stored honestly

Three typed event families live in PostgreSQL (ADR 025): searches
(each with a random request id, latency, method, result count, cache
hit, correction flags), clicks (opt-in, joined to their search by
that request id) and crawl fetches. Job activity is deliberately NOT
duplicated - the job system from Phase 8 already stores it, and the
dashboards read it directly.

Privacy is structural, not a promise: the tables have **no column**
for an IP address, a user id, a cookie or a device fingerprint, and a
test asserts that. Queries are stored as salted hashes by default
(raw text only when an operator explicitly flips a flag), and there
is no session identity at all - just per-request randomness.
Retention is a setting; `atlas analytics purge` deletes what expired.

## Metrics and logs: the live picture

`/api/v1/admin/metrics` (authenticated - metrics reveal traffic)
serves our own Prometheus-format registry: HTTP request counts and
durations by route, search latency by method, error rates, queue
depth, index size, cache hit rate, worker heartbeats, process CPU and
Python heap. The gauges are read from the live system *at scrape
time*. We deliberately did not add Prometheus/Grafana containers
(ADR 026): the built-in dashboards must stand alone, and the endpoint
is scrape-compatible anyway. Logs are one JSON object per line with
the same request id the API returns, so any UI number can be traced
to its request. OpenTelemetry tracing is parked with the reason
written down.

## The control room

Nine pages (ADR 027), all on the same design tokens:

- **Overview** - health, latency, queue depth, index size, failures.
- **Search analytics** - volume, methods, exact latency percentiles,
  top and zero-result queries (each links into the Compare view to
  investigate), cache hit rate, CTR - with a visible synthetic
  traffic label and filter.
- **Index** - segments, vocabulary, disk, domains, with real merge
  and rebuild actions.
- **Crawl management** - job feed, distributions, pause/resume/purge.
- **Documents** - the metadata store with status filters and re-crawl.
- **Evaluation** - every committed report and a per-query diff.
- **Configuration** - the effective settings, read-only, redacted.
- **Search Lab** - see below.

## Search Lab: the real runner behind sliders

Pick a benchmark and method, move k1, b, field weights, fusion weight
and rerank depth - the run is a **real evaluation job on the queue**.
The UI polls the job's actual status (queued, running, ...) with a
real elapsed timer, then shows the runner's metrics next to the BM25
baseline and a per-query wins/losses table. A losing query opens in
the Compare view. Held-out dev numbers are labeled as such, and every
report is saved to a history the Evaluation page lists.

## The load script, and why it is labeled

`make load` replays benchmark queries against a running API at a
configurable rate, marking every event it causes `synthetic`. The
dashboards show an "includes synthetic traffic" badge and can hide
those events - synthetic traffic is never presented as real users.

## Review questions

1. The privacy rule says "no user identifiers". A search and its click
   are still joinable through `request_id` - explain why that is not a
   user identifier (what can it not do that a cookie can?), and what
   would change if it were persisted client-side.
2. `/metrics` histogram percentiles are bucket-interpolated while the
   Search analytics page shows exact percentiles. Where exactly do the
   two numbers come from, and why can they legitimately disagree for
   the same traffic?
3. A Search Lab run is a queue job, not a blocking HTTP request.
   Trace what the browser does between clicking "Run evaluation" and
   seeing NDCG - which states are real server states, and what would a
   fake spinner have hidden from you if the job dead-lettered?
