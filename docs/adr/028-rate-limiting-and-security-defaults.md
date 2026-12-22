# ADR 028: Rate limiting and security defaults

- Status: accepted (2026-12-22, Phase 10)

## Context

The Phase 10 brief requires configurable rate limiting on public
endpoints, secure headers, strict CORS and a test that every
non-public route requires auth. Some of these have an obvious safe
default; rate limiting does not: a too-tight default breaks the
legitimate bursty use (benchmarks, the latency smoke test, the load
script), a too-loose one is security theater.

## Decision

- **Rate limiting is OFF by default** (`ATLAS_API__RATE_LIMIT__ENABLED`),
  with a configurable window and budget. Reason: the API's normal users
  include batch tools that legitimately burst (our own benchmark and
  load scripts run hundreds of requests); a default that breaks them
  would be "fixed" by silently raising the limit until it means
  nothing. A public deployment (the PLAN's demo) enables it explicitly
  with its own budget - the deployment guide shows the setting, and the
  test proves the limiter works when enabled (429 + Retry-After +
  standard error body).
- **The limiter keys on the bearer token hash when present** (one
  abusive token is limited even behind NAT), else the client address.
  Honest caveat: behind a reverse proxy the client address is the
  proxy unless it forwards the real one - covered in deployment.md.
- **Secure headers are always on** (nosniff, DENY framing,
  no-referrer, COOP, a restrictive CSP for the JSON API). They cannot
  break API clients, so there is no reason to make them optional.
- **CORS stays an explicit allowlist from config**, default
  `http://localhost:3000` only (ADR 014); the Authorization header is
  allowed because the admin surface needs it.
- **Auth is tested by enumeration**: a test walks every route from the
  OpenAPI schema and fails if any non-public route answers 2xx without
  a token - new routes cannot silently ship unauthenticated.

## Consequences

- The public-demo memory/request budget lives in deployment.md, where
  the limit is chosen with the deployment, not hidden in a default.
- `docs/security.md` records the threat model and what is out of scope.
