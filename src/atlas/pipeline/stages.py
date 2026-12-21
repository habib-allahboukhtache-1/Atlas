"""Pipeline stage handlers (Phase 8; ADRs 022-024).

Every handler is a closure over a `PipelineContext` and is
idempotent: crawl pages are keyed by (final URL, content hash),
extraction is the Phase 1 upsert, dedupe consults a persistent
registry, embed uses deterministic point IDs, and index goes through
`apply_batch`'s ledger. A stage re-delivered after a crash converges
to the same state; nothing is ever duplicated.
"""

from __future__ import annotations

import base64
import json
import logging
import uuid
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from atlas.analysis.minhash import BandIndex, MinHasher, MinHashSignature
from atlas.crawler.crawl import CrawlEngine, FetchedPage
from atlas.crawler.fetch import Fetcher
from atlas.crawler.frontier import Frontier
from atlas.crawler.history import CrawlHistory
from atlas.crawler.policy import CrawlPolicy
from atlas.crawler.robots import RobotsCache
from atlas.embeddings.build import build_embeddings
from atlas.indexing.incremental import DocumentChange, apply_batch
from atlas.ingestion.loaders import default_loaders
from atlas.ingestion.models import ContentKind
from atlas.ingestion.pipeline import IngestionPipeline
from atlas.jobs.registry import register_handler

if TYPE_CHECKING:
    from pathlib import Path

    from atlas.jobs.models import Job
    from atlas.pipeline.context import PipelineContext

__all__ = [
    "BULK_IMPORT",
    "CRAWL",
    "DEDUPE",
    "EMBED",
    "EXTRACT",
    "INDEX",
    "SUBMIT_URL",
    "DuplicateRegistry",
    "crawl_policy",
    "register_pipeline_handlers",
]

logger = logging.getLogger("atlas.pipeline")

CRAWL = "crawl"
EXTRACT = "extract"
DEDUPE = "dedupe"
EMBED = "embed"
INDEX = "index"
SUBMIT_URL = "submit_url"
BULK_IMPORT = "bulk_import"
EVAL = "eval"
REBUILD_INDEX = "rebuild_index"

_CONTENT_KIND_BY_TYPE = {
    "text/html": ContentKind.HTML,
    "application/xhtml+xml": ContentKind.HTML,
    "text/plain": ContentKind.PLAIN_TEXT,
    "text/markdown": ContentKind.MARKDOWN,
    "application/pdf": ContentKind.PDF,
}


def crawl_policy(context: PipelineContext) -> CrawlPolicy:
    """The typed settings as a CrawlPolicy (empty allowlist by default)."""
    crawl = context.settings.crawl
    return CrawlPolicy(
        allowed_domains=frozenset(crawl.allowed_domains),
        allow_loopback=crawl.allow_loopback,
        user_agent=crawl.user_agent,
        requests_per_second=crawl.requests_per_second,
        request_timeout=crawl.request_timeout,
        max_redirects=crawl.max_redirects,
        max_page_bytes=crawl.max_page_bytes,
        max_attempts=crawl.max_attempts,
        max_depth=crawl.max_depth,
        max_pages=crawl.max_pages,
        respect_robots=crawl.respect_robots,
        tombstone_after_failures=crawl.tombstone_after_failures,
    )


@dataclass(slots=True)
class DuplicateRegistry:
    """Persistent near-duplicate state: signatures per doc + LSH bands.

    Saved as one JSON file (atomic write). ``register`` returns the
    id of an existing near-duplicate when the estimated Jaccard is at
    or above the threshold, else records the document and returns None.
    """

    path: Path | None = None
    threshold: float = 0.8
    bands: int = 8
    num_perm: int = 64
    _signatures: dict[str, tuple[int, ...]] = field(default_factory=dict)
    _band_index: BandIndex = field(init=False)

    def __post_init__(self) -> None:
        self._band_index = BandIndex(bands=self.bands)
        if self.path is not None and self.path.exists():
            raw = json.loads(self.path.read_text(encoding="utf-8"))
            for doc_id, values in raw.items():
                signature = MinHashSignature(tuple(values))
                self._signatures[doc_id] = signature.values
                self._band_index.add(doc_id, signature)

    def register(self, doc_id: str, text: str) -> str | None:
        """None when unique (now recorded), else the near-duplicate's id.

        A document is never its own duplicate: its previous signature
        is replaced, not compared against (re-crawls update, they do
        not block themselves).
        """
        hasher = MinHasher(num_perm=self.num_perm)
        signature = hasher.signature(text)
        best = self._band_index.best_near_duplicate(signature, threshold=self.threshold)
        if best is not None and best[0] != doc_id:
            return best[0]
        self._signatures[doc_id] = signature.values
        self._band_index.add(doc_id, signature)  # replaces stale bands
        self._save()
        return None

    def _save(self) -> None:
        if self.path is None:
            return
        import os
        import tempfile

        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=self.path.parent, prefix=".dupes-")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                json.dump(
                    {doc: list(values) for doc, values in sorted(self._signatures.items())},
                    handle,
                )
            os.replace(tmp_name, self.path)
        except BaseException:
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)
            raise

    def __len__(self) -> int:
        return len(self._signatures)


def register_pipeline_handlers(context: PipelineContext) -> None:
    """Register every pipeline job type on the global registry."""
    register_handler(CRAWL, lambda job: _crawl(context, job))
    register_handler(EXTRACT, lambda job: _extract(context, job))
    register_handler(DEDUPE, lambda job: _dedupe(context, job))
    register_handler(EMBED, lambda job: _embed(context, job))
    register_handler(INDEX, lambda job: _index(context, job))
    register_handler(SUBMIT_URL, lambda job: _submit_url(context, job))
    register_handler(BULK_IMPORT, lambda job: _bulk_import(context, job))
    register_handler(EVAL, lambda job: _eval(context, job))
    register_handler(REBUILD_INDEX, lambda job: _rebuild_index(context, job))


# --- crawl --------------------------------------------------------------------


def _crawl(context: PipelineContext, job: Job) -> None:
    seeds = [str(url) for url in job.payload.get("seed_urls", [])]
    if not seeds:
        raise ValueError("crawl job needs seed_urls")
    max_pages = int(job.payload.get("max_pages", context.settings.crawl.max_pages))
    policy = crawl_policy(context)
    fetcher = Fetcher(policy=policy)

    state_dir = context.crawl_state_dir
    history = CrawlHistory(path=state_dir / "history.json" if state_dir else None)
    frontier_path = state_dir / "frontier.json" if state_dir else None
    frontier = Frontier.load(frontier_path) if frontier_path else Frontier()

    delivered = 0

    def on_page(page: FetchedPage) -> None:
        nonlocal delivered
        context.queue.enqueue(
            EXTRACT,
            {
                "url": page.url,
                "final_url": page.final_url,
                "content_type": page.content_type,
                "body_b64": base64.b64encode(page.body).decode("ascii"),
                "content_hash": page.content_hash,
                "elapsed_s": page.elapsed_s,
            },
            idempotency_key=f"extract:{page.final_url}:{page.content_hash}",
            max_attempts=context.settings.queue.max_attempts,
        )
        delivered += 1

    engine = CrawlEngine(
        policy=policy,
        fetcher=fetcher,
        robots=RobotsCache(fetcher=fetcher),
        history=history,
        frontier=frontier,
        on_page=on_page,
        frontier_path=frontier_path,
    )
    engine.seed(seeds)
    stats = engine.run(max_pages=max_pages)
    logger.info(
        "crawl done",
        extra={
            "job_id": job.id,
            "fetched": stats.fetched,
            "not_modified": stats.not_modified,
            "errors": stats.errors,
            "blocked": stats.blocked_by_robots,
            "delivered": delivered,
        },
    )


def _submit_url(context: PipelineContext, job: Job) -> None:
    url = str(job.payload.get("url", ""))
    if not url:
        raise ValueError("submit_url job needs url")
    context.queue.enqueue(
        CRAWL,
        {"seed_urls": [url], "max_pages": int(job.payload.get("max_pages", 1))},
        idempotency_key=f"crawl:{url}",
    )


def _bulk_import(context: PipelineContext, job: Job) -> None:
    from pathlib import Path

    raw_path = str(job.payload.get("path", ""))
    if not raw_path:
        raise ValueError("bulk_import job needs path")
    target = Path(raw_path)
    pipeline = IngestionPipeline(context.store, context.content, default_loaders())
    report = pipeline.ingest_path(target) if target.is_file() else pipeline.ingest_dir(target)
    for item in report.items:
        if item.status.value in ("created", "updated"):
            doc = context.store.get_by_source(item.canonical_source)
            if doc is not None:
                context.queue.enqueue(
                    INDEX,
                    {
                        "doc_id": str(doc.id),
                        "content_hash": doc.content_hash,
                        "tombstone": False,
                    },
                    idempotency_key=f"index:{doc.id}:{doc.content_hash}",
                )
                if context.semantic is not None:
                    context.queue.enqueue(
                        EMBED,
                        {"doc_id": str(doc.id)},
                        idempotency_key=f"embed:{doc.id}:{doc.content_hash}",
                    )
    if not report.ok:
        failed = [i.canonical_source for i in report.items if i.status.value == "failed"]
        raise RuntimeError(f"bulk import had failures: {failed}")


def _rebuild_index(context: PipelineContext, job: Job) -> None:
    """Control-room action: a real full index rebuild from the store."""
    from atlas.indexing.rebuild import rebuild_index

    report = rebuild_index(context.store, context.content, context.index.root)
    logger.info(
        "index rebuilt",
        extra={
            "job_id": job.id,
            "indexed": report.indexed,
            "num_docs": report.num_docs,
            "segments": report.segments,
        },
    )


def _eval(context: PipelineContext, job: Job) -> None:
    """Search Lab run: the REAL experiment runner, saved by job id (ADR 027)."""
    from atlas.evaluation.lab import LabParams, run_lab, save_lab_report
    from atlas.evaluation.runner import canonical_sources_by_uuid

    params = LabParams.model_validate(job.payload)

    def document_text(doc_id: uuid.UUID) -> str:
        try:
            body, _headings = context.content.load_cleaned(doc_id)
        except (OSError, ValueError):
            return ""
        return body

    report = run_lab(
        params,
        index=context.index,
        doc_id_by_uuid=canonical_sources_by_uuid(context.store),
        semantic=context.semantic,
        reranker=context.reranker,
        document_text=document_text,
    )
    save_lab_report(job.id, report)
    logger.info(
        "lab evaluation done",
        extra={"job_id": job.id, "method": params.method, "ndcg": report["metrics"]["ndcg"]},
    )


# --- extract ------------------------------------------------------------------


def _extract(context: PipelineContext, job: Job) -> None:
    final_url = str(job.payload["final_url"])
    content_type = str(job.payload.get("content_type", "")).split(";")[0].strip().lower()
    kind = _CONTENT_KIND_BY_TYPE.get(content_type)
    if kind is None:
        logger.info(
            "extract skipped: unsupported content type",
            extra={"job_id": job.id, "content_type": content_type, "url": final_url},
        )
        return
    raw = base64.b64decode(str(job.payload["body_b64"]), validate=True)
    pipeline = IngestionPipeline(context.store, context.content, default_loaders())
    report = pipeline.ingest_bytes(final_url, raw, kind=kind)
    if not report.ok:
        raise RuntimeError(f"extraction failed for {final_url}: {report.summary()}")
    doc = context.store.get_by_source(final_url)
    if doc is None:
        raise RuntimeError(f"extraction produced no document for {final_url}")
    logger.info(
        "extract done",
        extra={
            "job_id": job.id,
            "url": final_url,
            "doc_id": str(doc.id),
            "status": report.summary(),
        },
    )
    context.queue.enqueue(
        DEDUPE,
        {"doc_id": str(doc.id)},
        idempotency_key=f"dedupe:{doc.id}:{doc.content_hash}",
    )


# --- dedupe -------------------------------------------------------------------


def _dedupe(context: PipelineContext, job: Job) -> None:
    doc_id = uuid.UUID(str(job.payload["doc_id"]))
    doc = context.store.get(doc_id)
    if doc is None:
        raise KeyError(f"dedupe: unknown document {doc_id}")
    registry = DuplicateRegistry(path=context.dedupe_index_path)
    try:
        body, _headings = context.content.load_cleaned(doc_id)
    except (OSError, ValueError):
        body = doc.title or doc.canonical_source
    duplicate_of = registry.register(str(doc_id), body)
    if duplicate_of is not None:
        logger.info(
            "dedupe: near-duplicate skipped",
            extra={"job_id": job.id, "doc_id": str(doc_id), "duplicate_of": duplicate_of},
        )
        return
    context.queue.enqueue(
        INDEX,
        {"doc_id": str(doc_id), "content_hash": doc.content_hash, "tombstone": False},
        idempotency_key=f"index:{doc_id}:{doc.content_hash}",
    )
    if context.semantic is not None:
        context.queue.enqueue(
            EMBED,
            {"doc_id": str(doc_id)},
            idempotency_key=f"embed:{doc_id}:{doc.content_hash}",
        )


# --- embed --------------------------------------------------------------------


def _embed(context: PipelineContext, job: Job) -> None:
    doc_id = uuid.UUID(str(job.payload["doc_id"]))
    if context.semantic is None or context.embedder is None or context.vector_store is None:
        # Honest no-op: the deployment has no semantic runtime.
        logger.info(
            "embed skipped: no semantic runtime", extra={"job_id": job.id, "doc_id": str(doc_id)}
        )
        return
    doc = context.store.get(doc_id)
    if doc is None:
        raise KeyError(f"embed: unknown document {doc_id}")
    meta = context.embedder.metadata
    context.vector_store.delete_document(doc_id, meta.version)  # stale chunks first
    report = build_embeddings(
        [doc],
        context.content,
        context.embedder,
        context.vector_store,
        context.settings.semantic.chunking,
    )
    logger.info(
        "embed done",
        extra={"job_id": job.id, "doc_id": str(doc_id), "chunks": report.chunks_embedded},
    )


# --- index --------------------------------------------------------------------


def _index(context: PipelineContext, job: Job) -> None:
    doc_id = uuid.UUID(str(job.payload["doc_id"]))
    change = DocumentChange(
        doc_id=doc_id,
        content_hash=str(job.payload.get("content_hash", "")),
        tombstone=bool(job.payload.get("tombstone", False)),
    )
    report = apply_batch(context.index, context.store, context.content, context.ledger, [change])
    logger.info(
        "index batch done",
        extra={
            "job_id": job.id,
            "doc_id": str(doc_id),
            "manifest": report.manifest_after,
            "committed": report.committed,
        },
    )
    if change.tombstone and context.embedder is not None and context.vector_store is not None:
        context.vector_store.delete_document(doc_id, context.embedder.metadata.version)
