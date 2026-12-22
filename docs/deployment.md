# Deploying ATLAS on one VPS

A single small VPS runs the whole stack with Docker Compose:
PostgreSQL (metadata), Qdrant (vectors), Redis (jobs), the API, the
workers and the frontend. This guide covers sizing from measured
numbers, TLS, reverse proxy and the demo profile.

## Memory budget (measured, not guessed)

Measured on the development machine (Windows 11, Python 3.13.7,
Docker Desktop) with `Get-Process` / `docker stats`:

| component | measured | notes |
|---|---|---|
| API process with index + MiniLM embedder + cross-encoder reranker loaded | **~675 MB RSS** | `scripts/sample_api.py` serving the 28-doc index with both models resident |
| Index build peak, 10,000-doc corpus | **~678 MB** | `tracemalloc` peak during rebuild (docs/benchmarks/performance.md) |
| Index build peak, 1,000-doc corpus | **~72 MB** | same |
| PostgreSQL 16 | ~60-100 MB | `docker stats`, idle |
| Qdrant | ~100-200 MB | grows with the collection |
| Redis 7 | ~10-20 MB | jobs only |
| Worker (no models) | ~150-250 MB | imports the engine |
| Frontend (next start) | ~100-150 MB | |

Recommended VPS: **4 GB RAM / 2 vCPU minimum** for the demo-plus
stack (API with models ~0.7 GB + Postgres + Qdrant + Redis + worker +
frontend leaves headroom). **8 GB** if you embed at SciFact scale or
scale workers. Disk: 20 GB (models ~0.5 GB cached, images ~2 GB,
indexes grow with the corpus).

The container numbers above are from `docker stats --no-stream`
against the running Compose stack; re-measure on your host - container
overheads vary by kernel and Docker version.

## First deployment

```bash
git clone https://github.com/habib-allahboukhtache-1/Atlas.git
cd Atlas
cp .env.example .env          # edit: admin tokens, CORS origin, salt
docker compose -f docker-compose.dev.yml --profile demo up -d --build
```

Services: `postgres`, `qdrant`, `redis`, `api` (port 8000),
`frontend` (port 3000), `worker`, and the `demo` seeder that ingests
the bundled sample corpus once.

Set the secrets in `.env` (never in git):

```dotenv
ATLAS_API__ADMIN_TOKEN=<long random value>
ATLAS_API__ADMIN_READ_TOKEN=<another long random value>
ATLAS_ANALYTICS__HASH_SALT=<random value>
ATLAS_API__CORS_ORIGINS=["https://search.example.com"]
```

The admin tokens are what the control room login accepts. Generate
them with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.

## Demo mode for a stranger

`docker compose -f docker-compose.dev.yml --profile demo up -d`
brings up everything with the sample corpus loaded - see the README
quickstart. On a laptop with Docker already running this is the
"working Atlas in minutes" path; the exact measured time is in
docs/RELEASE_CHECKLIST.md.

## TLS and reverse proxy

Terminate TLS at a reverse proxy in front of the API and the frontend
(Caddy is the shortest config):

```
search.example.com {
    reverse_proxy 127.0.0.1:3000
}
api.example.com {
    reverse_proxy 127.0.0.1:8000
}
```

nginx equivalent: two `server` blocks with `proxy_pass
http://127.0.0.1:{3000,8000};` and your certbot certificates.

Two things to get right behind a proxy:

1. **CORS**: `ATLAS_API__CORS_ORIGINS` must list the real frontend
   origin (`https://search.example.com`), never `*`.
2. **Rate limiting keyed per client**: `request.client` is the proxy
   unless it forwards the address. If you enable rate limiting
   (`ATLAS_API__RATE_LIMIT__ENABLED=true`), configure the proxy to set
   `X-Forwarded-For` and run uvicorn with `--proxy-headers` (Compose's
   `atlas serve` does not strip headers; the proxy is trusted only if
   you say so). Without that, one shared bucket covers all clients -
   still a limit, just not fair.

## Scaling workers

```bash
docker compose -f docker-compose.dev.yml up -d --scale worker=3
```

Workers are stateless; each one claims jobs atomically from Redis.
Container names are project-generated (no fixed `container_name`), so
scaling works out of the box.

## Upgrades

```bash
git pull
docker compose -f docker-compose.dev.yml --profile demo up -d --build
```

Migrations run automatically in the api service (`alembic upgrade
head` before `atlas serve`). Back up first (below) - a migration is
one-way in practice.

## Backups

```bash
atlas backup --to /srv/backups/$(date +%F)     # index + content + metadata
atlas restore --from /srv/backups/2026-12-22   # verified restore
```

Also snapshot the PostgreSQL and Qdrant volumes (`docker run --rm -v
atlas_pgdata:/data -v /srv/backups:/backup alpine tar czf
/backup/pg.tgz -C /data .`) - the atlas backup command covers the
documents table, the volumes cover everything else.

## Log rotation

The containers log to Docker's json-file driver. Bound it in
`/etc/docker/daemon.json`:

```json
{"log-driver": "json-file", "log-opts": {"max-size": "20m", "max-file": "5"}}
```

or per compose service with `logging:` options. The API's structured
JSON lines are designed for ingestion by any log tool.

## Hardening checklist for a public box

- Firewall: expose only 80/443 (and SSH); the compose ports are for
  the proxy.
- Set both admin tokens; never reuse them.
- `ATLAS_API__RATE_LIMIT__ENABLED=true` with a budget you measured.
- Keep `.env` out of git and backups you share.
- `ATLAS_ANALYTICS__STORE_QUERY_TEXT` stays off unless you have a
  reason (privacy, docs/privacy.md).
- Watch disk: indexes and HF model caches grow.
