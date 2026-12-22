"""Incremental indexing + visibility consistency (Phase 8, ADR 024)."""

from __future__ import annotations

import threading
from typing import TYPE_CHECKING

import pytest

from atlas.indexing.incremental import (
    BatchReport,
    ChangeKind,
    DocumentChange,
    IndexLedger,
    apply_batch,
)
from atlas.indexing.index import Index
from atlas.retrieval.engine import SearchMethod, search
from tests.evaluation_support import build_fixture_stack

if TYPE_CHECKING:
    from pathlib import Path

    from tests.evaluation_support import FixtureStack


@pytest.fixture()
def deployed(tmp_path: Path) -> FixtureStack:
    """A fixture stack with its index and a separate ledger path."""
    return build_fixture_stack(tmp_path)


def _changes(stack: FixtureStack, doc_id: object, digest: str | None) -> list[DocumentChange]:
    return [DocumentChange(doc_id=doc_id, content_hash=digest or "", tombstone=False)]  # type: ignore[arg-type]


def test_hash_skip_and_update_cycle(deployed: FixtureStack, tmp_path: Path) -> None:
    assert deployed.store is not None and deployed.content is not None
    index = Index(tmp_path / "fresh-index")  # empty writer view
    ledger = IndexLedger()
    doc = deployed.store.all_documents()[0]

    first = apply_batch(
        index, deployed.store, deployed.content, ledger, _changes(deployed, doc.id, "hash-a")
    )
    assert first.created == 1 and first.committed
    assert first.manifest_after == first.manifest_before + 1  # exactly one commit

    # Re-delivery with the same hash: nothing happens at all.
    again = apply_batch(
        index, deployed.store, deployed.content, ledger, _changes(deployed, doc.id, "hash-a")
    )
    assert again.unchanged == 1 and not again.committed

    # New content hash: delete + re-add in ONE commit.
    updated = apply_batch(
        index, deployed.store, deployed.content, ledger, _changes(deployed, doc.id, "hash-b")
    )
    assert updated.updated == 1 and updated.committed
    assert updated.manifest_after == updated.manifest_before + 1
    assert index.document_ids().count(doc.id) == 1  # never duplicated


def test_tombstone_removes_document(deployed: FixtureStack) -> None:
    assert deployed.store is not None and deployed.content is not None
    index = Index(deployed.index.root)
    ledger = IndexLedger()
    doc = deployed.store.all_documents()[0]

    apply_batch(index, deployed.store, deployed.content, ledger, _changes(deployed, doc.id, "h1"))
    assert doc.id in index.document_ids()

    tomb = apply_batch(
        index,
        deployed.store,
        deployed.content,
        ledger,
        [DocumentChange(doc_id=doc.id, content_hash="", tombstone=True)],
    )
    assert tomb.tombstoned == 1
    assert doc.id not in index.document_ids()
    assert ledger.indexed_hash(doc.id) is None


def test_ledger_persists_and_resumes(deployed: FixtureStack, tmp_path: Path) -> None:
    assert deployed.store is not None and deployed.content is not None
    index = Index(deployed.index.root)
    ledger_path = tmp_path / "ledger.json"
    doc = deployed.store.all_documents()[0]
    apply_batch(
        index,
        deployed.store,
        deployed.content,
        IndexLedger(ledger_path),
        _changes(deployed, doc.id, "h1"),
    )

    # "Restart": a fresh ledger reads the file and still skips.
    restarted = IndexLedger(ledger_path)
    report = apply_batch(
        index, deployed.store, deployed.content, restarted, _changes(deployed, doc.id, "h1")
    )
    assert report.unchanged == 1 and not report.committed


def test_one_batch_is_one_commit_for_many_documents(deployed: FixtureStack, tmp_path: Path) -> None:
    assert deployed.store is not None and deployed.content is not None
    index = Index(tmp_path / "fresh-index")
    docs = deployed.store.all_documents()[:5]
    changes = [DocumentChange(doc_id=doc.id, content_hash=f"h-{n}") for n, doc in enumerate(docs)]
    report = apply_batch(index, deployed.store, deployed.content, IndexLedger(), changes)
    assert report.created == 5
    assert report.manifest_after == report.manifest_before + 1


def test_redelivery_after_commit_is_idempotent(deployed: FixtureStack, tmp_path: Path) -> None:
    # Simulates a worker killed between commit and ack: the job re-runs.
    assert deployed.store is not None and deployed.content is not None
    index = Index(tmp_path / "fresh-index")
    ledger = IndexLedger()
    doc = deployed.store.all_documents()[0]
    first = apply_batch(
        index, deployed.store, deployed.content, ledger, _changes(deployed, doc.id, "h1")
    )
    num_docs_after_first = index.num_docs
    second = apply_batch(
        index, deployed.store, deployed.content, ledger, _changes(deployed, doc.id, "h1")
    )
    assert first.created == 1
    assert second.unchanged == 1 and not second.committed
    assert index.num_docs == num_docs_after_first  # nothing duplicated


def test_missing_content_is_reported_not_fatal(deployed: FixtureStack) -> None:
    assert deployed.store is not None and deployed.content is not None
    index = Index(deployed.index.root)
    doc = deployed.store.all_documents()[0]
    (deployed.content.root / "cleaned" / f"{doc.id}.txt").unlink()
    report = apply_batch(
        index, deployed.store, deployed.content, IndexLedger(), _changes(deployed, doc.id, "h1")
    )
    assert report.missing == 1 and not report.committed


def test_concurrent_searches_see_consistent_snapshots(deployed: FixtureStack) -> None:
    """W7: a reader sees the whole before or the whole after batch."""
    assert deployed.store is not None and deployed.content is not None
    writer = Index(deployed.index.root)
    ledger = IndexLedger()
    docs = deployed.store.all_documents()[:3]

    before_snapshot = _snapshot(deployed.index, "telescope")
    changes = [DocumentChange(doc_id=doc.id, content_hash=f"c-{n}") for n, doc in enumerate(docs)]

    observed: list[frozenset[str]] = []
    stop = threading.Event()

    def reader() -> None:
        while not stop.is_set():
            # One request = one manifest read (the API's reload_if_stale).
            request_view = Index(deployed.index.root)
            observed.append(frozenset(_snapshot(request_view, "telescope")))

    thread = threading.Thread(target=reader, daemon=True)
    thread.start()
    try:
        apply_batch(writer, deployed.store, deployed.content, ledger, changes)
    finally:
        stop.set()
        thread.join(timeout=10)

    after_snapshot = _snapshot(Index(deployed.index.root), "telescope")
    legal = {before_snapshot, frozenset(after_snapshot)}
    assert observed, "reader thread never ran"
    illegals = [seen for seen in observed if seen not in legal]
    assert not illegals, "a search saw a half-applied batch"


def test_api_search_picks_up_external_commits(deployed: FixtureStack, tmp_path: Path) -> None:
    """The visibility rule end to end: a worker's commit becomes visible.

    The API process holds a long-lived Index; a separate writer (the
    worker) commits from the same directory. The next search must
    reload the manifest and see the change (ADR 024).
    """
    from fastapi.testclient import TestClient

    from atlas.api import create_app
    from atlas.config import isolated_settings

    assert deployed.store is not None and deployed.content is not None
    app = create_app(
        settings=isolated_settings(),
        store=deployed.store,
        index=deployed.index,
        content=deployed.content,
        engine=deployed.engine,
    )
    client = TestClient(app)
    before = client.get("/api/v1/search", params={"query": "telescope"}).json()
    assert before["total"] == 5
    top = before["results"][0]["doc_id"]

    # A separate writer tombstones the top document (a worker would).
    writer = Index(deployed.index.root)
    import uuid

    assert writer.delete(uuid.UUID(top))

    after = client.get("/api/v1/search", params={"query": "telescope"}).json()
    assert after["total"] == 4  # the API reloaded the new manifest
    assert all(result["doc_id"] != top for result in after["results"])


def _snapshot(index: Index, query: str) -> frozenset[str]:
    results = search(index, query, SearchMethod.BM25, k=10)
    return frozenset(str(result.doc) for result in results)


def test_change_kinds_and_report_defaults() -> None:
    assert ChangeKind.CREATED.value == "created"
    empty = BatchReport()
    assert empty.changed == 0 and not empty.committed
