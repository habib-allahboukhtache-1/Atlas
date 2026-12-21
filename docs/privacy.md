# Privacy policy for analytics (Phase 9, ADR 025)

This document is normative for what ATLAS stores about searches.
Implementation: `src/atlas/analytics/`, enforcement tests:
`tests/test_analytics_events.py`.

## What is never stored

- **IP addresses** - there is no column for one, anywhere.
- **User identifiers** - no accounts, no cookies, no device
  fingerprints, no user agents are persisted with events.
- **Session identity** - none is stored at all. The only correlating
  value is a random per-request `request_id` (128-bit, generated per
  request, never derived from the caller), used solely to join a
  click to the search it came from. It is not persisted on the
  client and does not identify a person across requests.

A test asserts that no analytics table has a column named for any
forbidden concept (`ip`, `user_id`, `session`, `cookie`, `email`,
`fingerprint`, ...). The policy is the schema.

## Query text

- **Hashed by default**: queries are stored as a salted SHA-256 of
  the normalized text. The salt comes from
  `ATLAS_ANALYTICS__HASH_SALT` or is generated once into the
  git-ignored data directory - hashes are not comparable across
  deployments and not reversible.
- **Raw text only on request**: `ATLAS_ANALYTICS__STORE_QUERY_TEXT=true`
  stores the query text too. The control room then shows a
  "query text stored" badge - an operator's explicit trade-off.

## Clicks

Click tracking is **opt-in** (`ATLAS_ANALYTICS__CLICK_TRACKING`).
When off, click requests are accepted and discarded (204). When on,
a click stores the joined `request_id`, the clicked document UUID and
its rank - nothing else.

## Crawl events

Crawl events store the domain (public data), a hash of the URL (not
the URL), the HTTP status, duration and size. No content.

## Retention

`ATLAS_ANALYTICS__RETENTION_DAYS` (default 30) bounds everything.
`atlas analytics purge` deletes older events (optionally
`--before <ISO timestamp>`), and the same purge runs at API startup.
The purge is tested per table.

## Synthetic traffic

The load script's events carry `synthetic: true` and dashboards label
them ("includes synthetic traffic"). Synthetic traffic is never
presented as real users.
