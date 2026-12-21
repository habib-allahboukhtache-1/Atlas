"""The Phase 8 ingestion pipeline as background jobs (ADR 022-024).

Job types (each registered as a handler in `atlas.jobs.registry`):

    crawl         seed URLs -> polite crawl -> extract jobs per page
    extract       fetched bytes -> Phase 1/2 ingestion -> dedupe job
    dedupe        exact-hash + MinHash near-duplicate check -> embed/index
    embed         chunks + vectors into the vector store (when available)
    index         incremental index batch (hash skip, delete+readd,
                  tombstone) with an after-commit ack
    submit_url    one URL into the crawl frontier
    bulk_import   a directory/file through the existing ingestion

Every handler is idempotent (ADR 022): re-delivery converges.
"""
