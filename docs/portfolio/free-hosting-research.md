# Free hosting research for the public demo (Phase 11 addendum, Step 1)

Checked: **2026-12-22**. Method: each provider's own pricing/docs page was
fetched directly (the `websearch` tool is unavailable in this setup, so
pages were fetched by URL with `webfetch`). Every claim below is marked:

- **[official]** - read on the provider's own page (URL given),
- **[third-party]** - from memory/secondary sources, NOT verified today,
- **[unverified]** - must be checked before signing up.

> Habib: re-check every [official] row before signing up too - free
> tiers change; the deploy checklist has the re-verification steps.

## 1. Managed services

### PostgreSQL - Neon

- **[official]** Free plan, $0/month, **no credit card required**,
  "permanent (not a trial)". 1 GB Postgres storage per project (20 GB
  account total), 100 CU-hours/project, autoscaling to 2 CU (8 GB
  RAM), **scale-to-zero after 5 min inactivity** (cannot be disabled on
  Free), 5 GB public egress/project/month. Compute resumes "typically
  within a few hundred milliseconds" on the next query.
  <https://neon.com/pricing> (page states "Last updated: 2026-12-14")
- Consequence for ATLAS: the API must retry the first connection after
  a cold database, and the readiness endpoint must wait - implemented.

### Redis - Upstash

- **[official]** Free plan: 250 MB data, 10 GB bandwidth, and per the
  FAQ **500K commands/month**; one database per free account; TLS
  supported. Pay-as-you-go: $0.20 per 100K commands.
  <https://upstash.com/pricing/redis>
- Consequence: at 500K commands/month a *continuously polling worker*
  blows the quota in days (see the measured budget in
  docs/portfolio/deploy-checklist.md). The free demo therefore runs
  without a persistent worker.

### Qdrant - Qdrant Cloud

- **[official]** Free Tier: "Free forever", single node,
  **0.5 vCPU / 1 GB RAM / 4 GB disk**. <https://qdrant.tech/pricing/>
- Consequence: the demo corpus (28 docs, ~28 chunks, 384-dim vectors)
  is far below this; the bootstrap script prints the estimate first.

## 2. Frontend hosting

### Vercel

- **[official]** Hobby plan $0/month: 1M CDN requests, 100 GB fast data
  transfer, 1M function invocations, 4 h fluid active CPU per month.
  "Hobby is free, and the first deploy does not need an account."
  <https://vercel.com/pricing>
- The frontend is a Next.js app with dynamic routes (search results are
  server-rendered per request) - that maps to Vercel Functions on
  Hobby, which is fine for a demo (the 4 h CPU is far above demo use).

### Cloudflare Pages - fallback

- **[unverified]** Free plan exists with static hosting and Pages
  Functions. Not checked today (only one candidate was required and
  Vercel was verified). Check <https://developers.cloudflare.com/pages/>
  limits before relying on it.

## 3. Container hosting (API + models)

### Hugging Face Spaces - Docker, CPU Basic

- **[official]** CPU Basic: **2 vCPU, 16 GB RAM, FREE**.
  <https://huggingface.co/pricing>
- **[official] re-checked later the same day** on the Spaces docs:
  Docker Spaces now "require a paid plan to create: PRO for personal
  accounts" (CPU Basic hardware itself is still listed free), the disk
  is **ephemeral** (Storage Buckets are the persistence option), the
  default port is **7860**, the container runs as **UID 1000**, and free
  Spaces "go to sleep" when unused.
  <https://huggingface.co/docs/hub/spaces-overview>,
  <https://huggingface.co/docs/hub/spaces-storage>,
  <https://huggingface.co/docs/hub/spaces-sdks-docker>
  This contradicts the "all card-free" assumption for the primary
  stack - the deploy checklist flags it and the fallback stack stays $0.
- **[unverified]** The exact sleep threshold and wake time are not
  documented - measure with `make smoke URL=...` (it prints "up after
  Xs") before a demo.
- Why it was the primary candidate: the measured API footprint
  (index + MiniLM + cross-encoder) is ~675 MB RSS - comfortably inside
  16 GB. **Superseded:** creation now requires a paid plan (see §4 note
  and ADR 030); the $0 stack runs the slim API on Railway/Render Free
  (512 MB) with inference on Cloudflare Workers AI.

### Koyeb / Render / SnapDeploy - fallback candidates

- **[unverified]** Their current free tiers, card requirements, RAM
  (typically 256-512 MB on free), sleep behavior and whether free
  instances can run Docker. Not checked today: verify
  <https://www.koyeb.com/pricing>, <https://render.com/pricing> and
  the SnapDeploy page before use. The 675 MB API barely fits typical
  512 MB free containers - this is the reason HF Spaces leads.

## 4. Chosen stacks

> **Superseded later the same day (2026-12-22) - see ADR 030.** The HF
> plan requirement below means the old primary stack is not $0 for a
> free account. The verified $0/no-card primary stack is now:
> **Railway Free** (slim API, models remote via **Cloudflare Workers
> AI Free**) + Neon + Upstash + Qdrant Cloud + Vercel, with **Render
> Free** as the drop-in fallback. The rows below are kept for history.

### Primary (all card-free per today's [official] rows) - SUPERSEDED

| role | provider | free allowance |
|---|---|---|
| frontend | Vercel Hobby | static + functions, 100 GB transfer |
| PostgreSQL | Neon Free | 1 GB, 100 CU-h, 5-min scale-to-zero |
| Redis | Upstash Free | 250 MB, 500K commands/month |
| Qdrant | Qdrant Cloud Free | 1 GB RAM / 4 GB disk |
| API + models | HF Spaces Docker CPU Basic | 2 vCPU, 16 GB RAM |

Reasoning: the models need RAM, and HF Spaces is now known to require a
paid plan to create Docker Spaces - this stack is NOT $0. The new
primary (ADR 030) moves inference to Cloudflare Workers AI so the API
fits 512 MB free containers.

### Fallback

| role | provider |
|---|---|
| frontend | Cloudflare Pages, or Vercel (unchanged - least constrained) |
| API + models | **Render Free** (512 MB, 750 hrs/mo, no card) running the same slim container; models via Cloudflare Workers AI |
| data | the same managed services, or the **lite profile** |

**Lite profile** (last resort, always works): one container, embedded
index + in-memory brute-force vectors + in-memory queue - the exact
stack the test suite runs - no external services at all. Fewer
features (no cross-process workers), full search.

## 5. Container hosts and inference, re-verified (2026-12-22, later pass)

All rows below were read on the provider's own pricing/docs pages
today, after the first pass above found the HF paid-plan blocker.

### Railway Free - NEW primary container host

- **[official]** $0/month, **no credit card required**, "does not
  expire". $5/month of usage credit (resets monthly), up to 1 project /
  3 services, each up to **1 vCPU / 512 MB RAM**, 1 GB ephemeral,
  0.5 GB volume. Services are serverless: they sleep after 5-10 min
  without outbound traffic and wake on the next request (a sleeping
  service costs $0). One-click Postgres/Redis/MySQL/MongoDB single-node.
  A 30-day trial (1 GB RAM) precedes Free for new accounts - the demo
  targets the permanent Free limits, not the trial.
  <https://railway.com/pricing>, <https://docs.railway.com/pricing/free-plan>
- Why it fits ATLAS now: with inference remote (below), the slim API
  measured ~97 MB working set serving search locally (Windows,
  2026-12-22) - inside 512 MB with ~5x headroom. With local PyTorch
  models (~675 MB RSS) it would not fit.

### Render Free - fallback container host

- **[official]** $0/month, **512 MB RAM**, custom Docker supported,
  **750 free instance hours/month** per workspace, spins down after
  15 min idle (~1 min wake), ephemeral filesystem (state must live in
  Neon/Qdrant - ATLAS already rebuilds at startup). No card needed for
  the free tier itself; without a payment method services suspend when
  included usage is exhausted rather than billing.
  <https://render.com/pricing>, <https://docs.render.com/free>

### Cloudflare Workers AI Free - NEW primary inference

- **[official]** Free allocation **10,000 Neurons/day** (resets 00:00
  UTC). `@cf/baai/bge-small-en-v1.5` = 1,841 Neurons/M input tokens,
  384 dims → ~5.4M embedding tokens/day. `@cf/baai/bge-reranker-base`
  = 283 Neurons/M tokens → ~35M rerank tokens/day.
  <https://developers.cloudflare.com/workers-ai/platform/pricing/>
- **[official]** Neither model is on the list of models requiring a
  paid billing method (same page). Whether signup itself demands a card
  was not stated on the pricing page - **[unverified]**, check at
  signup; the deploy checklist lists it as a stop condition.
- **[official]** REST shape: `POST /client/v4/accounts/{id}/ai/run/{model}`
  with `{"text": [...], "pooling": "cls"}` →
  `{"result": {"data": [[...]], "shape": [N, D]}}`; reranker
  `{"query": ..., "contexts": [{"text": ...}]}` →
  `{"result": {"response": [{"id": i, "score": s}]}}`.
  <https://developers.cloudflare.com/workers-ai/models/bge-small-en-v1.5/>,
  <https://developers.cloudflare.com/workers-ai/models/bge-reranker-base/>
- Rate limits are per-task (embeddings 3,000 req/min) - far above demo
  traffic. <https://developers.cloudflare.com/workers-ai/platform/limits/>

### Ruled out today

- **[official] HF Spaces**: creating Gradio/Docker Spaces requires a
  paid plan (PRO personal / Team orgs); CPU Basic hardware listing is
  free but creation is gated.
  <https://huggingface.co/docs/hub/spaces-overview>
- **[official] Koyeb**: pricing page now starts at Pro $29/mo + compute
  (after joining Mistral AI); no free compute tier listed.
  <https://www.koyeb.com/pricing>
- **[official] Fly.io**: Free plan's $5/mo allowance requires a credit
  card on file ("once you add a card"); all orgs require a card.
  <https://fly.io/pricing>
- **[official] HF Inference Providers**: "Free Users: Monthly Credits
  None - credits purchase required". PRO gets $2/mo.
  <https://huggingface.co/docs/inference-providers/pricing>
- **[official] Northflank Sandbox**: "A valid payment method is
  required to help prevent abuse" (up to $20/mo resources).
  <https://northflank.com/pricing>
- **[official] Modal**: pay-per-second GPU/CPU with no free allowance
  on the pricing page (CPU $0.0000131/core/s, memory
  $0.00000222/GiB/s). <https://modal.com/pricing>

## 6. What I could NOT verify today (Habib must check)

- Cloudflare Workers AI signup: whether account creation itself asks
  for a card (the pricing page does not say; the two BAAI models are
  not on the paid-billing-method list). Stop condition in the checklist.
- Railway Free after the 30-day trial: re-confirm the $5/mo credit and
  512 MB cap still hold (checklist §1 log).
- Cloudflare Pages: current free limits (only relevant for the
  frontend fallback; Vercel Hobby is the primary).
- Upstash: whether Lua-internal Redis calls count toward the 500K
  command quota (assume YES - the budget is written conservatively).
