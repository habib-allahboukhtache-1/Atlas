# Deploying the ATLAS public demo — 100% free, no card

Requirements this stack was chosen for: **$0/month, no credit card,
permanent free tiers, runs without Habib's PC turned on**, all 7 search
modes live. Verified against official pricing/docs on **2026-12-22**
(details: `docs/portfolio/free-hosting-research.md` §5, ADR 030).

Companion docs: `docs/benchmarks/redis-command-budget.md` (measured
Redis cost), `docs/deployment.md` (single-VPS deployment),
`docs/adr/029-public-demo-posture.md` (demo mode), and
`docs/adr/030-remote-inference-backend.md` (why inference is remote).

**Free tiers change.** Section 1 is the re-verification procedure;
section 7 is the log. Every signup below should show **no card field** —
if one appears, stop and use the fallback in §3 instead of entering it.

## 0. What gets deployed

```
browser ──> Vercel Hobby (frontend, Next.js)
                │  NEXT_PUBLIC_API_BASE
                ▼
         Railway Free (slim ATLAS API, no PyTorch, 512 MB)
            │            │             │              │
            ▼            ▼             ▼              ▼
         Neon        Upstash      Qdrant Cloud   Cloudflare Workers AI
      (Postgres)     (Redis)        (vectors)    (embeddings + rerank)
```

Every external service is optional configuration: without Qdrant the
API uses in-memory vectors; without Redis the job surface is an honest
503; without Cloudflare credentials the local-model path answers 503
`semantic_unavailable` (never silent degradation). The demo is
read-only (`ATLAS_DEMO__MODE=true`): search is public, admin writes are
403 even for an operator token (ADR 029).

Inference is remote **only** for the arithmetic (text→vector,
query+text→score). The from-scratch IR core — index, BM25/BM25F, RRF
fusion, snippets, queue — stays in ATLAS (AGENTS.md rule 1).

## 1. Re-verify the free tiers before signing up

For each provider: open the URL, log the date and what the page says
today in §7, and stop if a row got worse (paid plan, card required,
limit cut).

| provider | page to open | what to check |
|---|---|---|
| Railway | <https://railway.com/pricing> and <https://docs.railway.com/pricing/free-plan> | Free $0, **no credit card**, $5/mo credit (never expires), 512 MB RAM/service, sleep-on-idle |
| Cloudflare Workers AI | <https://developers.cloudflare.com/workers-ai/platform/pricing/> | 10,000 Neurons/day; the two BAAI models NOT on the "requires paid billing method" list; signup asks for no card **[unverified — check at signup]** |
| Neon | <https://neon.com/pricing> | Free $0, no card, 1 GB, 100 CU-h, 5-min scale-to-zero |
| Upstash | <https://upstash.com/pricing/redis> | 250 MB / 10 GB bandwidth / 500K commands per month; TLS included |
| Qdrant Cloud | <https://qdrant.tech/pricing/> | Free Tier 0.5 vCPU / 1 GB RAM / 4 GB disk |
| Vercel | <https://vercel.com/pricing> | Hobby $0: 1M function invocations, 100 GB transfer |
| Render (fallback) | <https://render.com/pricing> and <https://docs.render.com/free> | Free $0, 512 MB RAM, 750 hrs/month, custom Docker |

> **Ruled out 2026-12-22:** HF Docker Spaces (paid plan required to
> create), Koyeb (no free tier), Fly.io (card required for $5/mo),
> HF Inference Providers (free users get $0 credits), Northflank
> Sandbox (payment method required), Modal (no free allowance).
> Research doc §5 has the URLs.

## 2. Primary stack, click by click

### 2.1 Neon (PostgreSQL)

1. <https://neon.com> → **Sign up** (GitHub or email) — no card.
2. **Create project**: name `atlas-demo`, region nearest Railway.
3. **Connection Details** → copy the **pooled** connection string
   (`postgresql://user:pass@ep-…-pooler.<region>.aws.neon.tech/neondb?sslmode=require`).
4. Change the scheme for SQLAlchemy: `postgresql+psycopg://…` (keep
   `?sslmode=require`).
5. Railway secret: `ATLAS_STORAGE__DATABASE_URL`. The API container
   runs `alembic upgrade head` at startup, so no local migrate step.

### 2.2 Upstash (Redis)

1. <https://upstash.com> → **Sign up** → **Create database**: name
   `atlas-demo`, a region near Railway, **TLS enabled**.
2. Copy the TLS URL (`rediss://default:<password>@<host>:<port>`).
3. Railway secrets: `ATLAS_QUEUE__REDIS_URL=rediss://…` and
   `ATLAS_QUEUE__BACKEND=redis`.
4. **Do not start a worker.** Measured idle-poll cost is ~90.7M
   commands/month at the shipped 0.2 s interval — the 500K free budget
   lasts ~4 hours (`docs/benchmarks/redis-command-budget.md`). One real
   job costs 24 commands; search traffic measured **0** Redis commands
   per request, so the demo never spends the quota.

### 2.3 Qdrant Cloud (vectors)

1. <https://cloud.qdrant.io> → **Sign up** → **Create cluster**
   (Free Tier: 0.5 vCPU / 1 GB RAM / 4 GB disk).
2. Copy the cluster URL and create an **API key**.
3. From a laptop (env-only, never committed):

   ```bash
   ATLAS_SEMANTIC__VECTOR__BACKEND=qdrant \
   ATLAS_SEMANTIC__VECTOR__QDRANT_URL=https://…cloud.qdrant.io \
   ATLAS_SEMANTIC__VECTOR__QDRANT_API_KEY=… \
   ATLAS_SEMANTIC__EMBEDDING__BACKEND=cloudflare \
   ATLAS_SEMANTIC__EMBEDDING__MODEL_NAME=@cf/baai/bge-small-en-v1.5 \
   ATLAS_SEMANTIC__RERANK__BACKEND=cloudflare \
   ATLAS_SEMANTIC__RERANK__MODEL_NAME=@cf/baai/bge-reranker-base \
   ATLAS_SEMANTIC__CLOUDFLARE__ACCOUNT_ID=… \
   ATLAS_SEMANTIC__CLOUDFLARE__API_TOKEN=… \
   python scripts/bootstrap_qdrant.py
   ```

   The script prints the size estimate first (28 docs ≈ 28 chunks ×
   384 dims × 4 B ≈ 0.04 MB — far under the 1 GB) and asks before
   uploading. IDs are deterministic from the source URL, so the
   collection matches what the deployed API ingests at startup.

### 2.4 Cloudflare Workers AI (embeddings + reranking)

1. <https://dash.cloudflare.com> → **Sign up** (email/GitHub) — stop if
   it asks for a card (see §1 unverified row).
2. **AI → Workers AI** → note the **Account ID** (dashboard URL / AI
   overview page shows it).
3. **My Profile → API Tokens → Create Token** (Workers AI template, or
   custom with Workers AI Read/Write). Copy it once — it is shown once.
4. Verify free allocation: Workers AI overview shows daily Neurons;
   `@cf/baai/bge-small-en-v1.5` and `@cf/baai/bge-reranker-base` must
   both be callable. Budget: 10,000 Neurons/day =
   ~5.4M embedding tokens **or** ~35M rerank tokens (or a mix). One
   query embedding (~10 tokens) ≈ 0.02 Neurons — the demo cannot
   exhaust this without millions of searches.
5. Railway secrets: `ATLAS_SEMANTIC__CLOUDFLARE__ACCOUNT_ID`,
   `ATLAS_SEMANTIC__CLOUDFLARE__API_TOKEN` (Token = Workers AI token).

### 2.5 Railway (API container)

1. <https://railway.com> → **Sign up** (GitHub) — **no credit card**.
   You start on a 30-day Trial (1 GB RAM); plan to downgrade to Free
   afterwards. The deploy below targets Free limits (512 MB), so it
   keeps working after the trial.
2. **New Project → Deploy from GitHub repo** → this repo. Railway
   detects the `Dockerfile`.
3. The repo `Dockerfile` installs only core deps (no `.[semantic]`) —
   **no PyTorch, no model downloads**. Startup command (Service →
   Settings → Deploy): the image entrypoint already runs
   `atlas serve`; override the command only if your Railway config
   needs it, to:

   ```text
   sh -c "alembic upgrade head && atlas ingest benchmarks/fixture/corpus.jsonl && atlas rebuild-index && atlas serve --host 0.0.0.0 --port $PORT"
   ```

   Railway injects `$PORT` (default 8080). The filesystem is
   ephemeral: state lives in Neon/Qdrant, and the startup rebuild
   recreates index+content from them. Set **Healthcheck Path**:
   `/api/v1/health`.
4. **Variables** (Secrets for tokens/passwords):

   | name | value |
   |---|---|
   | `ATLAS_STORAGE__DATABASE_URL` | Neon URL (secret) |
   | `ATLAS_STORAGE__DATA_DIR` | `/app/data` |
   | `ATLAS_STORAGE__INDEX_DIR` | `/app/indexes` |
   | `ATLAS_QUEUE__BACKEND` | `redis` |
   | `ATLAS_QUEUE__REDIS_URL` | Upstash TLS URL (secret) |
   | `ATLAS_SEMANTIC__VECTOR__BACKEND` | `qdrant` |
   | `ATLAS_SEMANTIC__VECTOR__QDRANT_URL` | Qdrant cluster URL |
   | `ATLAS_SEMANTIC__VECTOR__QDRANT_API_KEY` | Qdrant key (secret) |
   | `ATLAS_SEMANTIC__EMBEDDING__BACKEND` | `cloudflare` |
   | `ATLAS_SEMANTIC__EMBEDDING__MODEL_NAME` | `@cf/baai/bge-small-en-v1.5` |
   | `ATLAS_SEMANTIC__EMBEDDING__DIM` | `384` |
   | `ATLAS_SEMANTIC__RERANK__BACKEND` | `cloudflare` |
   | `ATLAS_SEMANTIC__RERANK__MODEL_NAME` | `@cf/baai/bge-reranker-base` |
   | `ATLAS_SEMANTIC__CLOUDFLARE__ACCOUNT_ID` | Cloudflare account ID |
   | `ATLAS_SEMANTIC__CLOUDFLARE__API_TOKEN` | Workers AI token (secret) |
   | `ATLAS_API__CORS_ORIGINS` | `["https://<project>.vercel.app"]` |
   | `ATLAS_API__RATE_LIMIT__ENABLED` | `true` |
   | `ATLAS_DEMO__MODE` | `true` |
   | `ATLAS_DEMO__ADMIN_READONLY` | `true` |
   | `ATLAS_DEMO__ADMIN_TOKEN` | fresh random value (secret) |
   | `ATLAS_ANALYTICS__HASH_SALT` | fresh random value (secret) |

   No operator token is set on a public host: demo mode refuses writes
   anyway, and a secret you do not need cannot leak. Generate values
   with `python -c "import secrets; print(secrets.token_urlsafe(32))"`.
5. **Networking → Generate Domain** → you get
   `https://<service>.up.railway.app`. Open
   `/api/v1/health` → `{"status": "ok"}`. First boot ingests + rebuilds
   (~seconds for 28 docs) and Railway first-spin can take a minute —
   the smoke tolerates this.

### 2.6 Vercel (frontend)

1. <https://vercel.com> → **Sign up** (GitHub), no card on Hobby.
2. **Add New → Project** → import this repo.
3. **Root Directory**: `frontend`.
4. **Environment Variables**: `NEXT_PUBLIC_API_BASE` =
   `https://<service>.up.railway.app` (Production + Preview).
   `NEXT_PUBLIC_*` is inlined at build time — changing it needs a
   redeploy.
5. Optional on Hobby: add `export const maxDuration = 60;` to
   `frontend/app/search/page.tsx` — a sleeping Railway service can take
   longer than the default function limit, and the page is
   server-rendered per request.
6. **Deploy** → open `https://<project>.vercel.app`.

### 2.7 Wire CORS and run the smoke

1. Set/refresh `ATLAS_API__CORS_ORIGINS` on Railway with the real
   Vercel origin and redeploy/restart the service.
2. From the repo:

   ```bash
   make smoke URL=https://<service>.up.railway.app SMOKE_ADMIN_TOKEN=<demo token>
   ```

   The smoke tolerates cold starts (waits up to 5 min for `/health`),
   checks `/ready`, a public search, admin 401 without a token, and —
   with the token supplied — that demo mode refuses writes with 403.
3. Search from the Vercel URL. After a nap the first page shows the
   "waking up" hint after 8 s; semantic modes work via Cloudflare.

## 3. Fallback stack

Use when Railway sleeps too slowly, the credit is spent, or signup
demands a card (then re-verify §1 first).

1. **API: Render Free** — same repo `Dockerfile`, same startup command
   (bind `$PORT`, default 10000 on Render), same variables as §2.5.
   Free: $0, 512 MB RAM, 750 hrs/month, ~1 min wake. The slim container
   fits exactly as on Railway. (Railway Trial's 1 GB is NOT required.)
2. **Or the lite profile** (last resort, always works — one container,
   no external services):

   ```bash
   docker compose -f docker-compose.dev.yml --profile lite up -d --build lite
   ```

   SQLite store, in-memory vectors, in-memory queue; fixture corpus
   ingested at startup. Full search, fewer background features.
   Frontend: `make dev-frontend` or Vercel pointing at it.
3. **Frontend**: keep Vercel (least constrained piece), or Cloudflare
   Pages after checking its current limits `[unverified]`.
4. Re-run the smoke against the new API URL; nothing else changes.

## 4. Measured vs quota

Every "measured" row comes from a real run in this repository; the
source is named so it can be re-checked.

| resource | measured | free quota | headroom |
|---|---|---|---|
| Slim API RAM (no PyTorch) | ~97 MB working set serving search (Windows, 2026-12-22) | 512 MB (Railway/Render Free) | ~5x |
| API RAM with local models | ~675 MB RSS (`docs/deployment.md`) | 512 MB | **does not fit** — why inference is remote |
| Redis, idle worker | 7 commands/poll → ~90.7M/month at 0.2 s (`docs/benchmarks/redis-command-budget.md`) | 500K/month (Upstash) | **exhausted in ~4 h** — no worker |
| Redis, one job lifecycle | 24 commands (same report) | 500K/month | ~20K jobs |
| Redis, web search | 0 commands/request (20 search+click requests, same report) | 500K/month | unbounded by search |
| Embeddings (Cloudflare) | ~10 tokens/query → ~0.02 Neurons | 10,000 Neurons/day | ~500K queries/day |
| Reranking (Cloudflare) | ~20 × ~300 tokens ≈ 6K tokens ≈ 1.7 Neurons/query | 10,000 Neurons/day | ~5,900 reranked queries/day |
| Vectors | 28 chunks × 384 × 4 B ≈ 0.04 MB (bootstrap estimate) | 1 GB RAM / 4 GB disk (Qdrant Free) | ~10,000× |
| Documents | 28 fixture docs (metadata in Postgres) | 1 GB (Neon Free) | negligible |

What was NOT measured and is treated as `[unverified]`: Railway/Render
wake latency after sleep, Neon compute-unit consumption per demo hour,
Vercel invocation count per visitor, Cloudflare signup card behaviour.

## 5. Sleep and wake behavior

| service | sleeps? | wakes on | what the user sees |
|---|---|---|---|
| Railway Free | yes, after 5-10 min without outbound traffic `[official]` | next request | ~seconds to ~1 min delay; UI shows the waking hint after 8 s |
| Render Free (fallback) | yes, after 15 min idle `[official]` | next request (~1 min) | same hint |
| Neon | yes, after 5 min inactivity `[official]` | next query, "typically within a few hundred milliseconds" | first search a bit slower; `/ready` retries |
| Cloudflare Workers AI | n/a (serverless) | request | sub-second typically |
| Upstash Redis | no sleep expected `[unverified]` | — | — |
| Qdrant Cloud | not documented `[unverified]` | — | — |
| Vercel | functions only run per request | request | sub-second cold start typically |

`/ready` exists exactly for this: it retries the database connection
(5 attempts with backoff by default) and reports each dependency, so a
warmer or orchestrator waits instead of guessing. The smoke script is
the manual warmer: run it before a demo.

## 6. Respectful keep-alive policy

The demo is a portfolio piece, not a service with an SLA. The policy:

- **Let it sleep by default.** Sleeping is what makes free hosting
  sustainable; continuously pinging to defeat it wastes shared compute
  and may violate provider terms.
- **One warm-up request before a demo or interview** is fine:

  ```bash
  make smoke URL=https://<service>.up.railway.app
  ```

  (or simply open the frontend once). A single request, not a loop.
- **Never a cron pinging every few minutes**, never a browser tab left
  polling the control room (each dashboard scrape reads Redis), and no
  persistent worker against the free Redis queue (measured above) or
  against Railway credit (an awake service burns the $5/mo).
- If the stack must be hot for a specific window, warm it just before
  the window and let it sleep afterwards.
- Record any exception in the re-verification log.

## 7. Re-verification log

Append one row per provider check (date, page, what it said, decision).
Nothing is re-verified in this checklist until a row exists here.

| date | provider | page | result | decision |
|---|---|---|---|---|
| 2026-12-22 | Railway | pricing + free-plan docs | Free $0, no card, $5/mo credit never expires, 512 MB RAM | **primary** (ADR 030) |
| 2026-12-22 | Render | pricing + free docs | Free $0, 512 MB RAM, 750 hrs/mo, Docker | fallback |
| 2026-12-22 | Cloudflare Workers AI | platform pricing + limits | 10,000 Neurons/day; both BAAI models not on paid-billing list | **primary inference**; signup card behaviour unverified |
| 2026-12-22 | HF Spaces | spaces-overview | Docker Spaces require paid plan (PRO) to create | ruled out |
| 2026-12-22 | Koyeb / Fly / HF Inference / Northflank / Modal | pricing pages | no free tier / card required / $0 credits / payment method / pay-per-use | ruled out |
| 2026-12-22 | Neon / Upstash / Qdrant / Vercel | pricing pages | as recorded in `free-hosting-research.md` | proceed |

## 8. Case study paragraph (free-tier limits)

> ATLAS runs its public demo on free tiers, and the interesting part is
> that free tiers are not "small servers" — they are services that
> scale to zero, with quotas that punish idle loops and resident
> models. The API with local PyTorch models needs ~675 MB, which rules
> out the 512 MB free containers everyone actually offers; moving only
> the embedding and reranking arithmetic to Cloudflare Workers AI's
> daily Neuron allowance (open-weight BAAI models, stdlib HTTP) drops
> the API to ~97 MB and fits Railway's permanent $0/no-card Free plan.
> The Redis free tier taught the second lesson: 500K commands a month,
> while one idle worker polling every 0.2 s costs about 90 million —
> four hours of budget — so the demo runs without a worker, the admin
> surface is deliberately read-only, and measured numbers, not hope,
> decided each choice. Search traffic itself costs zero Redis commands;
> the design simply stopped paying for background work nobody asked
> for. The API treats every external service as optional configuration,
> so the same image runs as a five-service deployment or as a single
> SQLite container when a provider is unavailable — and the readiness
> endpoint and UI say "waking up" instead of pretending the first
> request after a nap is broken.

## 9. Troubleshooting and rollback

- **`/ready` 503 with `database.ok: false`**: the Neon URL is wrong or
  still waking — it retries; check the error string in the response.
- **Semantic 503 `semantic_unavailable`**: missing/wrong Cloudflare
  credentials or model name (error detail names the model, never the
  token); check the Railway logs. Lexical search keeps working.
- **Frontend shows API errors**: `NEXT_PUBLIC_API_BASE` changed without
  a redeploy (inlined at build time), or CORS does not list the Vercel
  origin.
- **Railway credit exhausted / services stopped**: usage resets monthly;
  meanwhile deploy the same image on Render Free (§3) with the same
  variables.
- **Cloudflare daily Neurons exhausted**: semantic/rerank answer 503
  until 00:00 UTC; lexical modes are unaffected. Re-run bootstrap only
  if the vector model changed.
- **Redis quota exhausted**: stop any worker; commands reset monthly.
- **Rollback**: redeploy the previous Vercel deployment and revert the
  Railway commit; Neon keeps the data. The lite profile is always
  available as the last resort.
