"""The polite, SSRF-hardened crawler (Phase 8, ADR 023).

Frontier with priority + depth, URL canonicalization, robots.txt
(with crawl-delay), per-domain politeness, sitemap parsing,
redirect/timeout/size limits, conditional requests and crawl
history. Tests and dev crawl ONLY the local fake web server
(`tests/fakeweb.py`); the allowlist is empty by default.
"""
