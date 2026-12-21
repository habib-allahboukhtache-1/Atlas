# ADR 023: Crawler safety - allowlist, SSRF, robots, politeness

- Status: accepted (2026-12-21, Phase 8)

## Context

The crawler touches the network, so every default must be safe:
nothing real is crawled in tests, no private address is ever
reachable, and no site is visited without permission.

## Decision

### Allowlist (default empty)

`CrawlPolicy.allowed_domains: frozenset[str] = frozenset()` - the
crawler refuses every URL whose host is not on it. `make demo` and the
e2e fake site add their own host explicitly. Matching is on the
canonical host (case-insensitive, port-insensitive), exact - no
wildcards in v1.

### SSRF protection (per hop, on resolved addresses)

Before every connection - including every redirect hop and every
robots/sitemap fetch:

1. scheme must be `http` or `https` (no file:, ftp:, data:, ...);
2. the host resolves (`socket.getaddrinfo`) and EVERY resolved
   address must be public: reject loopback, private, link-local,
   multicast, reserved, unspecified (IPv4 and IPv6 - `::1`,
   `127.0.0.0/8`, `10/8`, `172.16/12`, `192.168/16`, `169.254/16`,
   `fe80::/10`, `fc00::/7`, ...);
3. the check runs again after each redirect (a public URL may
   redirect to `http://127.0.0.1/`);
4. response size is capped while reading (oversized -> error),
   content-type must be text/html or text/plain for pages;
5. DNS rebinding note: we resolve, check, then connect by hostname -
   a rebind between check and connect is a known residual risk of
   hostname-based clients; documented here rather than claimed solved.

The single exception is an explicit `allow_loopback=True` test policy
flag (used only by the fake-web-server tests); its default is False
and the default-refusal is itself tested.

### robots.txt

Fetched once per host and cached (with expiry). The parser implements
the common subset: `User-agent` groups (our UA token matches the group
case-insensitively; `*` as fallback), `Disallow`, `Allow` (longest-match
wins), and `Crawl-delay`. Disallowed URLs are recorded in the crawl
history as `blocked_by_robots`, never fetched. Robots fetch failures:
5xx/timeouts -> assume allowed but apply the default politeness delay;
404 -> allowed; 401/403 -> treat as disallowed (the conservative
read).

### Politeness

Per-domain token bucket: `requests_per_second` (default 1.0) and the
robots `Crawl-delay` (the stricter of the two wins). One crawl worker
per domain in v1 (the frontier leases domains), so politeness cannot
be raced.

### User-Agent

`AtlasBot/0.1 (+https://github.com/habib-allahboukhtache-1/Atlas;
contact: <configured>)` - configurable, and the contact URL is part of
the default so a stranger's site can reach someone.

### Fetch limits

Max redirects (5), request timeout (10 s), max page bytes (2 MB),
retries with backoff on 5xx/timeouts (3 attempts), conditional
requests with `If-None-Match`/`If-Modified-Since` from the crawl
history (304 -> unchanged).

### URL canonicalization

Lowercase scheme/host; drop default ports (80/443); drop fragments;
sort query parameters; strip known tracking parameters
(`utm_*`, `fbclid`, `gclid`); collapse duplicate slashes in the path;
trailing-slash policy: keep a non-root trailing slash as-is but unify
for duplicate detection via the stored canonical form; keep the query
otherwise intact.

### Tests only against the fake web server

`tests/fakeweb.py` serves committed fixtures from
`tests/fixtures/fakeweb/` over a threaded local HTTP server:
pages, a sitemap + sitemap index, robots.txt (disallow + crawl-delay),
redirects (incl. to a blocked path), 404/500, a slow endpoint, and
duplicate pages. No test ever opens a socket to a real site - the
policy's loopback exception exists only for this server.

## Consequences

- Crawl history (per URL: status, etag, last-modified, content hash,
  failure count, timestamps) is the incremental-recrawl state (ADR
  024).
- `CrawlPolicy` is typed config (ADR 003): env-overridable, defaulted
  to safe.
