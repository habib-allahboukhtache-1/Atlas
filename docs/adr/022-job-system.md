# ADR 022: In-house job system - delivery guarantees and semantics

- Status: accepted (2026-12-21, Phase 8)

## Context

Phase 8 needs background processing (crawl, extract, dedupe, embed,
index) without a hosted queue and without pulling in another
project's job framework. Redis is the mandated backend; tests must
run without any external service. The brief says: build a small job
system inside Atlas behind an interface.

## Delivery guarantee: at-least-once (honest statement)

A job is guaranteed to RUN at least once, and may run more than
once. Exactly-once delivery is impossible across a crash boundary
without distributed transactions; claiming otherwise would be a lie.
Consequently:

- **Every handler must be idempotent.** The pipeline stages are
  designed around this: ingest is upsert-by-content-hash (Phase 1
  semantics), index updates are per-document replace-or-delete
  keyed by document ID, and vector upserts are deterministic point
  IDs. Re-running a stage converges to the same state.
- Duplicates are detectable: a job's `idempotency_key` identifies
  the logical unit of work; enqueueing the same key while a job is
  pending/running returns the existing job instead of a second one.

## Decision

`src/atlas/jobs/` - a `Queue` protocol with two implementations:

- **`InMemoryQueue`** (tests): same semantics as Redis, thread-safe.
- **`RedisQueue`** (production): Redis lists/hashes; a claim is
  `BLMOVE`-style atomic move into a per-worker processing list, so
  two workers can never claim the same job (the atomicity lives in
  Redis, not in Python).

Semantics, all tested on the in-memory implementation (parity with
Redis is exercised by the integration test):

- **Job**: id (uuid4), type, JSON payload, status
  (queued | running | succeeded | failed | dead), attempts,
  max_attempts, created/updated timestamps, idempotency key.
- **Visibility timeout**: a claimed job is invisible to other workers
  for `visibility_timeout`; a worker that dies leaves the job in the
  processing list and it is re-queued once the timeout expires
  (reaper). This is what makes "kill a worker mid-job" recoverable.
- **Retries**: failures increment `attempts` and re-enqueue with
  exponential backoff `base * 2^(attempts-1)` plus jitter
  (`random.Random(seed)` configurable for tests), capped at
  `max_backoff`. At `max_attempts` the job goes to the **dead-letter
  queue** (`dead`), where it stays inspectable/retryable.
- **Concurrency limits**: per job type (a worker never runs more than
  `N` jobs of a type at once) and per worker (total threads).
- **Graceful shutdown**: SIGINT/SIGTERM stop claiming new jobs, let
  running jobs finish (bounded by a drain timeout), then exit;
  unfinished jobs remain claimed and return via visibility timeout.

New dependency: `redis` (Python client, BSD) - the backend the PLAN
and brief mandate. It is test-only optional in CI: the Redis queue's
integration test is env-gated like the Postgres ones, while all
queue semantics are tested on the in-memory implementation.

## Consequences

- Handlers are the idempotency boundary; the pipeline stages carry
  their own tests for "run twice = same state".
- Dead-lettered jobs are data, not garbage: `atlas jobs list/retry/
  purge` exposes them.
