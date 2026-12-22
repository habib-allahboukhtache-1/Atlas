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
- Why it is the primary candidate: the measured API footprint
  (index + MiniLM + cross-encoder) is ~675 MB RSS - comfortably inside
  16 GB - and the only free CPU container with that much memory that we
  know of.

### Koyeb / Render / SnapDeploy - fallback candidates

- **[unverified]** Their current free tiers, card requirements, RAM
  (typically 256-512 MB on free), sleep behavior and whether free
  instances can run Docker. Not checked today: verify
  <https://www.koyeb.com/pricing>, <https://render.com/pricing> and
  the SnapDeploy page before use. The 675 MB API barely fits typical
  512 MB free containers - this is the reason HF Spaces leads.

## 4. Chosen stacks

### Primary (all card-free per today's [official] rows)

| role | provider | free allowance |
|---|---|---|
| frontend | Vercel Hobby | static + functions, 100 GB transfer |
| PostgreSQL | Neon Free | 1 GB, 100 CU-h, 5-min scale-to-zero |
| Redis | Upstash Free | 250 MB, 500K commands/month |
| Qdrant | Qdrant Cloud Free | 1 GB RAM / 4 GB disk |
| API + models | HF Spaces Docker CPU Basic | 2 vCPU, 16 GB RAM |

Reasoning: the models need RAM, and HF Spaces is the only free CPU
container with 16 GB; the managed data services are all documented
card-free; the frontend is the least constrained piece. The API serves
the full search surface (lexical, semantic, hybrid, rerank) with the
embedded/in-memory fallbacks allowed by the brief when a managed
service is unavailable - every external service is optional
configuration.

### Fallback

| role | provider |
|---|---|
| frontend | Cloudflare Pages |
| API + models | Koyeb/Render free instance (verify RAM first) |
| data | the same managed services, or the **lite profile** |

**Lite profile** (last resort, always works): one container, embedded
index + in-memory brute-force vectors + in-memory queue - the exact
stack the test suite runs - no external services at all. Fewer
features (no cross-process workers), full search.

## 5. What I could NOT verify today (Habib must check)

- HF Spaces: sleep/wake policy, disk persistence, background-process
  rules, whether Docker Spaces on free CPU have any inactivity pause.
- Koyeb/Render/SnapDeploy: current free RAM, card requirements.
- Cloudflare Pages: current free limits.
- Upstash: whether Lua-internal Redis calls count toward the 500K
  command quota (assume YES - the budget is written conservatively).
