# Security: threat model and hardening

Phase 10 (S4). Implementation: `src/atlas/api/security.py`,
`src/atlas/crawler/policy.py`, `src/atlas/api/admin.py`; tests:
`tests/test_api_security.py`, `tests/test_api_admin.py`,
`tests/test_crawler_policy.py`, `tests/test_scan_secrets.py`.

## What ATLAS protects

1. **The host and its network** (SSRF): the crawler must never be a
   proxy to private services. Every hop - pages, redirects, robots,
   sitemaps - is checked: http(s) only, allowlisted host, and every
   resolved address must be public (loopback, private, link-local,
   multicast, reserved, IPv4-mapped IPv6 all refused). The allowlist
   is empty by default. Response size and content type are capped.
2. **The admin surface**: every `/admin` route requires a bearer
   token with a role (operator writes, viewer reads), tested by
   enumeration - a new unauthenticated route fails CI. No tokens
   configured means the whole surface is closed (503).
3. **Analytics privacy**: no IPs, user ids, cookies or session
   identity can even be stored (schema-enforced); queries are salted-
   hashed by default; retention bounds the data.
4. **The browser**: the frontend renders API text as React text
   nodes (never `dangerouslySetInnerHTML` for content); a hostile-
   document test proves markup arrives as inert JSON data; the API
   sends nosniff / DENY / no-referrer / COOP / restrictive CSP.
5. **Secrets**: tokens and salts come from environment variables only;
   a scanner (patterns for provider keys, private keys, secret-named
   long assignments with an explicit allowlist for the documented
   throwaway e2e tokens) walks the ENTIRE git history.

## Threat model

| threat | in scope? | mitigation |
|---|---|---|
| malicious crawled page steering the crawler to internal services | yes | SSRF checks per hop on resolved addresses (ADR 023) |
| crawled page containing scripts/markup | yes | extraction strips scripts; API emits text; UI renders text nodes (XSS test) |
| abusive client flooding the API | yes | configurable rate limiting (ADR 028), request size and result-window limits |
| unauthorized admin access | yes | token auth + roles on every route, enumeration-tested |
| leaked secrets in the repo | yes | env-only secrets + full-history scan in the gate |
| vulnerable dependencies | yes | pip-audit + npm audit in CI with a documented policy |
| SQL injection | yes | SQLAlchemy Core parameterized statements everywhere (no string-built SQL) |
| path traversal through document ids / file names | yes | ids are UUIDs parsed before any path use; content paths derive from UUIDs |
| denial of service beyond rate limiting | **partly** | bounds exist; a real DDoS is a network-layer concern (proxy/CDN) |
| TLS interception / MITM | **out of scope** | terminate at a reverse proxy (deployment.md) |
| a compromised host or Docker daemon | **out of scope** | assumes a trusted operator |
| DNS rebinding between our resolve-check and connect | **residual** | documented honestly in ADR 023 (no IP pinning in v1.0) |
| side channels / model inversion from embeddings | **out of scope** | the embeddings are not exposed |
| abuse of the public demo | partly | rate limiting + request budget (deployment.md) |

## Dependency policy

CI runs `pip-audit` (Python) and `npm audit --audit-level=high`
(frontend) on every push. Policy:

- **any** reported vulnerability fails the build - a waiver is an
  explicit, reviewed change (e.g. `--ignore-vuln` with a comment
  naming the CVE, why it is unreachable, and an expiry), never a
  silent pass;
- upgrade-first: bump the dependency if a fixed version exists;
- dev-only findings are still reported; if truly unreachable they get
  the same documented waiver.

Current waivers: **CVE-2026-137940** (pillow 13.0.0, transitive via
pypdf): no fixed release exists, and the vulnerable code paths are
image handling that ATLAS never invokes (text extraction only). The
waiver lives in `ci.yml` with this reason and is re-checked on every
pillow release (roadmap.md).

## Secret policy

- Never commit tokens, salts, keys or `.env`. `.gitignore` covers
  `.env`; the e2e tokens in `playwright.config.ts` are explicit
  throwaway values (named in the scanner's allowlist).
- The deploy salt and admin tokens are generated values in the
  environment (deployment.md).
- `scripts/scan_secrets.py` walks the whole history at the gate; the
  latest run is recorded in RELEASE_CHECKLIST.md.

## Containers

The worker image pins its base by digest and runs as a non-root user
(uid 10001). The frontend image runs as `atlas` (non-root); its base
is tag-pinned with the reason recorded in the file.

## Reporting a vulnerability

This is a personal open-source project: open a private report via the
repository's GitHub Security advisories, or contact the maintainer
listed in `pyproject.toml`. Please do not file a public issue for a
security bug.
