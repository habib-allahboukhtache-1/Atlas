# Phase 8, in plain language: crawling the web without losing anything

Phases 1-7 built a search engine over documents you hand it. Phase 8
gives it a way to *fetch* documents from the web - politely, safely
and incrementally - and the background machinery to do that work as
reliable jobs instead of one fragile script.

## The job system: at-least-once, and honest about it

There is no such thing as exactly-once delivery across a crash: if a
worker dies after doing the work but before saying "done", the queue
cannot know which happened. So ATLAS promises **at-least-once**
(ADR 022) and makes every handler **idempotent** - running it twice
converges to the same state.

`Queue` is an interface with two implementations: an in-memory one
(the reference semantics, used by tests) and a Redis one (production;
the atomicity of "who claims this job" lives in Redis itself, in a
Lua script, so two workers can never receive the same job). A job
has an id, type, JSON payload, status (queued, running, succeeded,
failed, dead), attempts, timestamps and an idempotency key. A claim
is invisible to other workers for a visibility timeout; if the
worker dies, the claim expires and a reaper puts the job back - that
one mechanism is what makes "kill the worker" survivable. Failed
attempts retry with exponential backoff plus jitter (a fleet of
retrying workers must not stampede), and after the last attempt the
job lands in the dead-letter queue, inspectable and retryable with
`atlas jobs`.

## The crawler: polite by construction

The crawler (ADR 023) refuses to be dangerous by default:

- **allowlist, empty by default** - nothing is crawled until a domain
  is explicitly configured;
- **SSRF protection on every hop**: the scheme must be http(s), the
  host must be allowlisted, and *every resolved address* must be
  public - checked again after each redirect, because a public URL
  can redirect to `http://127.0.0.1/`. Loopback, private, link-local
  and reserved ranges (IPv4 and IPv6, mapped addresses included)
  are refused; the only exception is an explicit test flag used by
  the fake web server;
- **robots.txt** is honored - `Disallow`/`Allow` with longest-match
  precedence, per-group crawl-delay, cached per host;
- **politeness**: a per-origin clock enforces
  `max(1/requests_per_second, crawl-delay)` on *every* request -
  pages, redirect hops, robots and sitemaps alike (the first version
  let redirect hops skip it; a timing test caught it);
- conditional requests (`If-None-Match` / `If-Modified-Since`) make
  recrawls cheap: unchanged pages come back as 304 and touch
  nothing downstream.

URLs are canonicalized before dedupe (case, default ports,
fragments, tracking parameters, sorted query strings, slashes), the
frontier is a priority+depth heap persisted to disk, and the crawl
history remembers each URL's ETag, content hash and failure count.
**Tests never touch a real website**: a threaded local server serves
committed fixtures - pages, robots with crawl-delay, a sitemap index,
redirects, 404/500, a slow endpoint, oversized and binary responses,
duplicates - and records request timestamps so politeness is asserted
on real timing.

## The pipeline as jobs

A crawl is a chain of job types, each idempotent:

```
crawl -> extract -> dedupe -> embed -> index
```

`extract` runs fetched bytes through the very same Phase 1/2 ingestion
pipeline as a file (the URL is the canonical source). `dedupe` checks
the exact content hash and a from-scratch **MinHash + banded LSH**
signature against everything indexed so far - near-duplicate pages
stop there instead of polluting the index. `embed` refreshes the
document's vectors (deterministic point IDs replace old ones;
skipped honestly when a deployment has no semantic runtime). `index`
is the incremental write below.

## Incremental indexing: hashes, batches, and what a reader can see

The content hash is the only change detector (ADR 024): same hash -
skip everything; new hash - delete the old document and add the new
one. A small on-disk ledger (doc -> indexed hash) makes re-delivery
after a crash a no-op. Tombstoning removes a document from the index
after repeated fetch failures (or a definitive 404). And the key
guarantee: **deletes and adds of one batch land in a single manifest
write**, and the index version advances only at that commit - a
search sees the whole before or the whole after state, never half a
batch (a concurrent-reader test pins this). The job is acked only
*after* the commit: a worker killed in between re-runs into a no-op.

## Running it

`make demo` crawls the bundled fake site end to end and searches the
result - no Docker, no internet. `make dev` serves the sample API;
`docker compose -f docker-compose.dev.yml up -d` brings up Postgres,
Qdrant, Redis and the worker (scale it with `--scale worker=3`). The
admin API (`POST /api/v1/admin/crawl`, `/ingest`,
`GET /admin/crawl/jobs`, `/admin/index/status`) is token-protected
with roles (operator vs viewer) from environment variables - no token
configured means the whole admin surface answers 503, closed by
default.

## Review questions

1. A worker dies after `apply_batch` committed but before the job was
   acked. Walk through what happens next and explain why the ledger
   check makes the second run a no-op - and what would go wrong if
   the job were acked *before* the commit instead.
2. The SSRF check runs again on every redirect hop. Construct the
   attack it prevents, and explain why checking only the first URL
   would be insufficient even though that URL is allowlisted.
3. The Redis queue claims jobs with an atomic Lua script while the
   in-memory queue uses a lock. What invariant must both preserve for
   the "two workers never run the same job" guarantee to hold - and
   why is that guarantee about *claims*, not about *execution*?
