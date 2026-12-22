# ATLAS operations runbook

How to run, scale, back up, restore, rebuild, verify and troubleshoot a
deployment. The architecture is in `docs/architecture.md`; this is
the operator's day-to-day manual.

## Start / stop

Local development (no Docker):

```bash
make dev        # sample API on :8000 + frontend on :3000
```

Full stack (Docker Compose: PostgreSQL, Qdrant, Redis, worker):

```bash
docker compose -f docker-compose.dev.yml up -d
```

Stop: `docker compose -f docker-compose.dev.yml down`
(data stays in the named volumes / mounted directories).

The API alone: `uvicorn "atlas.api.app:create_app" --factory --port 8000`.

## Scale workers

```bash
docker compose -f docker-compose.dev.yml up -d --scale worker=3
```

Workers are stateless: they claim jobs atomically from Redis, so any
number can run. Per-type concurrency is a worker setting
(`ATLAS_QUEUE__PER_TYPE_CONCURRENCY`), total threads
`ATLAS_QUEUE__CONCURRENCY`.

## Queue operations

```bash
atlas jobs list [--status dead] [--type crawl]   # inspect
atlas jobs retry <job_id>                        # re-queue a dead job
atlas jobs purge [--status succeeded]            # delete jobs
```

The control room (`/admin/crawl`) exposes the same actions over HTTP.

## Back up / restore

```bash
atlas backup --to backups/2026-12-22     # index + content + metadata rows
atlas restore --from backups/2026-12-22  # replaces index/content, re-upserts metadata
```

Restore ends with a full `atlas index verify` - a restore that does
not verify exits non-zero. Backups are plain directories: copy them
off the machine like any file.

## Rebuild the index

The index is derived data - the document store and content are the
truth:

```bash
atlas rebuild-index        # whole index from the store
atlas index verify         # then prove it: checksums + statistics
```

A corrupt segment is detected at open (checksum) and reported by
`verify`; rebuild is the documented recovery.

## Verify

```bash
atlas index verify         # exit 0 = consistent, 1 = problems listed
```

Checks: segment checksums, manifest commit hash, per-field token totals
against the stats section, dictionary df against postings, live vs
tombstoned documents.

## Analytics maintenance

```bash
atlas analytics purge                  # delete events past retention
atlas analytics purge --before 2026-12-01T00:00:00
```

Retention: `ATLAS_ANALYTICS__RETENTION_DAYS` (default 30).

## Troubleshooting

| symptom | likely cause | fix |
|---|---|---|
| `504`/timeouts from the UI | backend not running | `make dev` or start uvicorn; check `/api/v1/health` |
| search returns `503 semantic_unavailable` | semantic extra not installed / models unavailable | install `.[semantic]`; lexical methods keep working |
| admin pages show `Could not reach the ATLAS backend` | wrong API base or CORS origin | set `NEXT_PUBLIC_API_BASE` / `ATLAS_API__CORS_ORIGINS` |
| admin API answers 503 `admin_disabled` | no tokens configured | set `ATLAS_API__ADMIN_TOKEN` (and `..._READ_TOKEN`) |
| `atlas index verify` exits 1 | corruption or a stale index | `atlas rebuild-index` |
| jobs stuck in `dead` | poison payload or a code bug | inspect the error (`atlas jobs list --status dead`), fix, `atlas jobs retry <id>` |
| worker claims nothing | queue paused | resume from the control room or `POST /admin/crawl/resume` |
| crawl fetches nothing | empty allowlist (the safe default) | `ATLAS_CRAWL__ALLOWED_DOMAINS=["example.com"]` |
| port conflict on :8000 | another service squats the port | `ATLAS_SAMPLE_PORT` (scripts) or run uvicorn on another port |

## Logs

The API and workers write one JSON object per line (`request_id`,
`job_id`, extras). Pipe `docker compose logs -f api worker` into your
log tool; per-day files: `docker compose logs --since` or your
driver's rotation settings (see deployment.md for log rotation).

## Health

- `GET /api/v1/health` - liveness (process up).
- `GET /api/v1/admin/index/status` - live index state (auth).
- `GET /api/v1/admin/analytics/health` - workers, queue, error rate,
  failures (auth).
- `GET /api/v1/admin/metrics` - the Prometheus-text metrics (auth).
