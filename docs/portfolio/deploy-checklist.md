# Deploying the ATLAS public demo on free hosting

Phase 11 addendum, Step 5. Companion documents:
`docs/portfolio/free-hosting-research.md` (the provider survey),
`docs/benchmarks/redis-command-budget.md` (the measured Redis budget),
`docs/deployment.md` (the single-VPS deployment) and
`docs/adr/029-public-demo-posture.md` (why the demo is read-only).

**Free tiers change.** Every provider row is marked with how it was
verified - `[official]` (read on the provider's page on 2026-12-22),
`[unverified]` (must be checked before signing up). Section 1 is the
re-verification procedure; section 7 is the log where results go.

## 0. What gets deployed

```
browser ──> Vercel (frontend, Next.js)
                │  NEXT_PUBLIC_API_BASE
                ▼
         HF Space (ATLAS API + models, Docker, port 7860)
            │            │             │
            ▼            ▼             ▼
         Neon         Upstash       Qdrant Cloud
      (Postgres)      (Redis)        (vectors)
```

Every external service is optional configuration: without Qdrant the
API uses in-memory brute-force vectors; without Redis the job surface
is an honest 503; the lite profile drops all three. The demo is
read-only (`ATLAS_DEMO__MODE=true`): search is public, admin writes are
403 even for an operator token (ADR 029).

## 1. Re-verify the free tiers before signing up

For each provider: open the URL, log the date and what the page says
today in section 7, and stop if a row got worse (paid plan, card
required, limit cut). Never copy an old number into a deployment.

| provider | page to open | what to check |
|---|---|---|
| Neon | <https://neon.com/pricing> | Free plan still $0, no card, 1 GB, 100 CU-h, 5-min scale-to-zero |
| Upstash | <https://upstash.com/pricing/redis> | 250 MB / 10 GB bandwidth / 500K commands per month; TLS included |
| Qdrant Cloud | <https://qdrant.tech/pricing/> | Free Tier 0.5 vCPU / 1 GB RAM / 4 GB disk, "free forever" |
| Hugging Face | <https://huggingface.co/pricing> **and** <https://huggingface.co/docs/hub/spaces-overview> | CPU Basic hardware cost **and** whether Docker Spaces still need a paid plan (see the note below) |
| Vercel | <https://vercel.com/pricing> | Hobby $0: 1M function invocations, 100 GB transfer |
| Cloudflare Pages (fallback) | <https://developers.cloudflare.com/pages/> | free limits and whether the Next.js adapter is still supported |
| Koyeb / Render (fallback) | <https://www.koyeb.com/pricing>, <https://render.com/pricing> | free instance RAM (must exceed the measured 675 MB API footprint) |

> **Re-checked 2026-12-22 - important:** the HF Spaces docs now state
> that Gradio and Docker Spaces "require a paid plan to create: PRO for
> personal accounts". CPU Basic *hardware* is still listed as free, but
> creating a Docker Space on a free account may not be possible. Decide
> before paying: the fallback stack (section 3) stays $0. The docs also
> confirm 16 GB RAM / 2 vCPU / 50 GB **ephemeral** disk, default port
> 7860, and that free Spaces sleep when unused.

## 2. Primary stack, click by click

### 2.1 Neon (PostgreSQL)

1. <https://neon.com> → **Sign up** (GitHub or email).
2. **Create project**: name `atlas-demo`, region nearest the Space.
3. Project dashboard → **Connection Details** → copy the **pooled**
   connection string
   (`postgresql://user:pass@ep-…-pooler.<region>.aws.neon.tech/neondb?sslmode=require`).
4. Change the scheme for SQLAlchemy: `postgresql+psycopg://user:pass@…`.
   Keep `?sslmode=require`.
5. This is the Space secret `ATLAS_STORAGE__DATABASE_URL`. The API runs
   `alembic upgrade head` at startup (section 2.4), so no local migrate step.

### 2.2 Upstash (Redis)

1. <https://upstash.com> → **Sign up** → **Create database**: name
   `atlas-demo`, a region near the Space, **TLS enabled**.
2. Database details → copy the TLS URL
   (`rediss://default:<password>@<host>:<port>`).
3. Space secrets: `ATLAS_QUEUE__REDIS_URL=rediss://…` and
   `ATLAS_QUEUE__BACKEND=redis`.
4. **Do not run a worker.** The measured idle-poll cost is
   ~90.7M commands/month at the shipped 0.2 s interval - the 500K free
   budget lasts ~4 hours (`docs/benchmarks/redis-command-budget.md`).
   Web search traffic measured 0 Redis commands per request, so the
   demo does not spend the quota.

### 2.3 Qdrant Cloud (vectors)

1. <https://cloud.qdrant.io> → **Sign up** → **Create cluster**
   (Free Tier: 0.5 vCPU / 1 GB RAM / 4 GB disk).
2. Copy the cluster URL (`https://…cloud.qdrant.io`) and create an
   **API key** in the cluster's dashboard.
3. From a laptop, with the environment set (never commit them):

   ```bash
   ATLAS_SEMANTIC__VECTOR__BACKEND=qdrant \
   ATLAS_SEMANTIC__VECTOR__QDRANT_URL=https://…cloud.qdrant.io \
   ATLAS_SEMANTIC__VECTOR__QDRANT_API_KEY=… \
   python scripts/bootstrap_qdrant.py
   ```

   The script prints the collection size estimate first (28 docs ≈ 28
   chunks × 384 dims × 4 B ≈ 0.04 MB of vectors - far under the 1 GB) and
   asks before uploading. Document IDs are deterministic from the source
   URL, so the collection matches what the deployed API ingests.
4. Space secrets: `ATLAS_SEMANTIC__VECTOR__BACKEND=qdrant`,
   `ATLAS_SEMANTIC__VECTOR__QDRANT_URL`, `ATLAS_SEMANTIC__VECTOR__QDRANT_API_KEY`.

### 2.4 Hugging Face Space (API + models)

1. <https://huggingface.co> → account (see the paid-plan note in
   section 1).
2. **New Space** → name `atlas-demo` → SDK **Docker** → hardware
   **CPU Basic** → visibility **Public** → Create.
3. Clone the Space repository and copy this repo's tree into it:

   ```bash
   git clone https://huggingface.co/spaces/<user>/atlas-demo
   cd atlas-demo
   # copy Atlas files (Dockerfile, pyproject.toml, README.md from the repo, src,
   # benchmarks, migrations, alembic.ini) - no .git, no local data
   ```

4. Replace the Space `README.md` with the metadata block (the file content
   is what makes it a Docker Space):

   ```yaml
   ---
   title: ATLAS Search Demo
   emoji: 🔭
   colorFrom: indigo
   colorTo: gray
   sdk: docker
   app_port: 7860
   pinned: false
   ---
   ```

5. Adapt the `Dockerfile` for Spaces - three edits to the repo one:
   - install the semantic extra: `pip install --no-cache-dir -e ".[semantic]"`;
   - run as UID 1000 (Spaces runs the container as user 1000):
     `RUN useradd --create-home --uid 1000 atlas && chown -R atlas:atlas /app`
   - serve on port 7860 and rebuild the ephemeral state at startup
     (the Space disk does not survive restarts; the real state lives in
     Neon/Qdrant):

   ```dockerfile
   ENTRYPOINT ["sh", "-c"]
   CMD ["alembic upgrade head && \
        atlas ingest benchmarks/fixture/corpus.jsonl && \
        atlas rebuild-index && \
        atlas serve --host 0.0.0.0 --port 7860"]
   ```

6. `git push` the Space. The Hub builds the image (watch the **Logs** tab).
7. Space **Settings → Variables and secrets** - add (Secrets for
   anything with a token or password):

   | name | value |
   |---|---|
   | `ATLAS_STORAGE__DATABASE_URL` | Neon URL (secret) |
   | `ATLAS_STORAGE__DATA_DIR` | `/data` |
   | `ATLAS_STORAGE__INDEX_DIR` | `/data/index` |
   | `ATLAS_QUEUE__BACKEND` | `redis` |
   | `ATLAS_QUEUE__REDIS_URL` | Upstash TLS URL (secret) |
   | `ATLAS_SEMANTIC__VECTOR__BACKEND` | `qdrant` |
   | `ATLAS_SEMANTIC__VECTOR__QDRANT_URL` | Qdrant cluster URL |
   | `ATLAS_SEMANTIC__VECTOR__QDRANT_API_KEY` | Qdrant key (secret) |
   | `ATLAS_API__CORS_ORIGINS` | `["https://<project>.vercel.app"]` |
   | `ATLAS_API__RATE_LIMIT__ENABLED` | `true` |
   | `ATLAS_DEMO__MODE` | `true` |
   | `ATLAS_DEMO__ADMIN_READONLY` | `true` |
   | `ATLAS_DEMO__ADMIN_TOKEN` | a fresh random value (secret) |
   | `ATLAS_ANALYTICS__HASH_SALT` | a fresh random value (secret) |

   No operator token is set on a public Space: demo mode refuses writes
   anyway, and a secret you do not need cannot leak.
8. Open `https://<user>-atlas-demo.hf.space/api/v1/health` - it should
   answer `{"status": "ok"}`. The first semantic request downloads the
   models (~2 × 90 MB) into the ephemeral cache - the "waking up" hint in
   the UI covers this.

### 2.5 Vercel (frontend)

1. <https://vercel.com> → **Sign up** (GitHub).
2. **Add New → Project** → import the Atlas repository.
3. **Root Directory**: `frontend` (the Next.js app, not the repo root).
4. **Environment Variables**: `NEXT_PUBLIC_API_BASE` =
   `https://<user>-atlas-demo.hf.space` (Production and Preview).
   `NEXT_PUBLIC_*` is inlined at build time - changing it needs a redeploy.
5. Optional but recommended on Hobby: add
   `export const maxDuration = 60;` to `frontend/app/search/page.tsx`
   before deploying - a sleeping Space can take longer than the default
   function limit, and the page is server-rendered per request.
6. **Deploy** → open `https://<project>.vercel.app`.

### 2.6 Wire CORS and run the smoke

1. Set/refresh `ATLAS_API__CORS_ORIGINS` on the Space with the real
   Vercel origin and let the Space restart.
2. From the repo:

   ```bash
   make smoke URL=https://<user>-atlas-demo.hf.space SMOKE_ADMIN_TOKEN=<demo token>
   ```

   The smoke tolerates cold starts (waiting up to 5 minutes for
   `/health`), checks `/ready`, a public search, that admin routes
   answer 401 without a token, and - when the token is supplied - that
   demo mode refuses writes with 403.
3. Search from the Vercel URL; the first result page after a nap shows
   the "waking up" hint after 8 seconds.

## 3. Fallback stack

Use when the Space needs a paid plan, RAM is too small, or the primary
stack is down.

1. **API**: a free container host with ≥ 1 GB RAM (the measured API
   footprint is ~675 MB - verify the current free RAM at the provider's
   pricing page). Deploy this repo's `Dockerfile` and run the same
   startup command as section 2.4 step 5, with the same environment.
2. **Or the lite profile** (last resort, always works - one container,
   no external services):

   ```bash
   docker compose -f docker-compose.dev.yml --profile lite up -d --build lite
   ```

   SQLite store, in-memory vectors, in-memory queue; the fixture corpus
   is ingested at startup. Fewer features (no cross-process workers),
   full search. Frontend: `make dev-frontend` or Vercel with
   `NEXT_PUBLIC_API_BASE` pointing at it.
3. **Frontend**: Cloudflare Pages (check the current limits and the
   Next.js adapter first - `[unverified]`), or keep Vercel - it is not the
   constrained piece.
4. Re-run the smoke against the new API URL; nothing else changes.

## 4. Measured vs quota

Every "measured" row comes from a real run in this repository; the
source is named so it can be re-checked.

| resource | measured | free quota | headroom |
|---|---|---|---|
| API + models memory | ~675 MB RSS (`docs/deployment.md`) | 16 GB (HF CPU Basic) | ~23× |
| Redis, idle worker | 7 commands/poll → ~90.7M/month at 0.2 s (`docs/benchmarks/redis-command-budget.md`) | 500K/month (Upstash) | **exhausted in ~4 h** - no worker |
| Redis, one job lifecycle | 24 commands (same report) | 500K/month | ~20K jobs |
| Redis, web search | 0 commands/request (20 search+click requests, same report) | 500K/month | unbounded by search |
| Vectors | 28 chunks × 384 dims × 4 B ≈ 0.04 MB (bootstrap estimate) | 1 GB RAM / 4 GB disk (Qdrant Free) | ~10,000× |
| Documents | 28 fixture docs (metadata in Postgres) | 1 GB (Neon Free) | negligible |

What was NOT measured and is treated as `[unverified]`: HF Space wake
latency, Neon compute-unit consumption per demo hour, Vercel invocation
count per visitor.

## 5. Sleep and wake behavior

| service | sleeps? | wakes on | what the user sees |
|---|---|---|---|
| HF Space | yes, "after a period of time if unused" on free hardware `[official docs]` | next HTTP request | a few seconds to tens of seconds of delay; the UI shows the waking hint after 8 s |
| Neon | yes, after 5 min inactivity `[official]` | next query, "typically within a few hundred milliseconds" | first search a bit slower; `/ready` retries |
| Upstash Redis | no sleep expected `[unverified]` | - | - |
| Qdrant Cloud | not documented `[unverified]` | - | - |
| Vercel | functions only run per request | request | sub-second cold start typically |

The `/ready` endpoint exists exactly for this: it retries the database
connection (5 attempts with backoff by default) and reports each
dependency, so a warmer or orchestrator can wait instead of guessing.
The smoke script is the manual warmer: run it before a demo.

## 6. Respectful keep-alive policy

The demo is a portfolio piece, not a service with an SLA. The policy:

- **Let it sleep by default.** Sleeping is the deal that makes free
  hosting sustainable; continuously pinging a Space to defeat it wastes
  shared compute and may violate the provider's terms.
- **One warm-up request before a demo or interview** is fine:

  ```bash
  make smoke URL=https://<user>-atlas-demo.hf.space
  ```

  (or simply open the frontend once). This is a single request, not a
  loop.
- **Never a cron pinging every few minutes**, never a browser tab left
  polling the control room (each dashboard scrape reads Redis), and no
  persistent worker against the free Redis queue (measured above).
- If the Space must be hot for a specific window, warm it just before
  the window and let it sleep afterwards.
- Record any exception in the re-verification log so it stays auditable.

## 7. Re-verification log

Append one row per provider check (date, page, what it said, decision).
Nothing is re-verified in this checklist until a row exists here.

| date | provider | page | result | decision |
|---|---|---|---|---|
| 2026-12-22 | HF Spaces | spaces-overview | Docker Spaces require a paid plan on personal accounts; 16 GB/2 vCPU/50 GB ephemeral; sleeps when unused | flagged - decide before paying |
| 2026-12-22 | HF Spaces | spaces-storage, spaces-sdks-docker | disk ephemeral; Storage Buckets for persistence; port 7860; UID 1000; secrets at runtime | startup rebuilds index from Neon |
| 2026-12-22 | Neon / Upstash / Qdrant / Vercel | pricing pages | as recorded in `free-hosting-research.md` | proceed |

## 8. Case study paragraph (free-tier limits)

> ATLAS runs its public demo on free tiers, and the interesting part is
> that free tiers are not "small servers" - they are services that scale
> to zero, with quotas that punish idle loops. The API and its models
> need ~675 MB, which rules out most 512 MB free containers but fits
> comfortably in a 16 GB Space; the real constraint is the Redis free
> tier: 500K commands a month, while one idle worker polling every 0.2 s
> costs about 90 million - four hours of budget. So the demo runs
> without a worker, the admin surface is deliberately read-only, and the
> measured numbers, not hope, decided each architecture choice. Search
> traffic itself costs zero Redis commands; the design simply stopped
> paying for background work nobody asked for. The API treats every
> external service as optional configuration, so the same image runs as
> a five-service deployment or as a single SQLite container when a
> provider is unavailable - and the readiness endpoint and UI say
> "waking up" instead of pretending the first request after a nap is
> broken.

## 9. Troubleshooting and rollback

- **`/ready` 503 with `database.ok: false`**: the Neon URL is wrong or
  still waking - it retries; check the error string in the response.
- **Search works, semantic 503 `semantic_unavailable`**: the semantic
  extra is not installed in the image, or the model download was
  blocked - check the Space logs.
- **Frontend shows API errors**: `NEXT_PUBLIC_API_BASE` was changed
  without a redeploy (it is inlined at build time), or CORS does not
  list the Vercel origin.
- **Redis quota exhausted**: stop any worker; commands reset monthly.
- **Rollback**: redeploy the previous Vercel deployment and revert the
  Space commit; Neon keeps the data. The lite profile is always
  available as the last resort.
