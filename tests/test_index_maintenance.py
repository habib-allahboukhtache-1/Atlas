"""Index verify + backup/restore (Phase 10, B3)."""

from __future__ import annotations

from typing import TYPE_CHECKING

import pytest

from atlas.indexing.maintenance import backup, restore, verify_index

if TYPE_CHECKING:
    from pathlib import Path

    from tests.evaluation_support import FixtureStack


def test_verify_healthy_index(stack: FixtureStack) -> None:
    report = verify_index(stack.index.root)
    assert report.ok, report.problems
    assert report.num_docs == 28
    assert report.segments >= 1
    assert report.manifest_version >= 1


def test_verify_detects_corruption_and_rebuild_recovers(
    stack: FixtureStack, tmp_path: Path
) -> None:
    # Corrupt one byte inside a segment file: the checksum must catch it.
    segment = stack.index.segment_paths()[0]
    data = bytearray(segment.read_bytes())
    data[len(data) // 2] ^= 0xFF
    segment.write_bytes(bytes(data))

    report = verify_index(stack.index.root)
    assert not report.ok
    assert any("checksum" in problem or "corrupt" in problem.lower() for problem in report.problems)

    # Recovery by rebuild: the index is derived data, the store is truth.
    from atlas.indexing.rebuild import rebuild_index

    assert stack.store is not None and stack.content is not None
    rebuild_index(stack.store, stack.content, stack.index.root)
    assert verify_index(stack.index.root).ok


def test_backup_restore_roundtrip(stack: FixtureStack, tmp_path: Path) -> None:
    assert stack.store is not None and stack.content is not None
    target = tmp_path / "backup"
    report = backup(target, index_root=stack.index.root, content=stack.content, store=stack.store)
    assert report.documents == 28
    assert report.index_bytes > 0
    assert (target / "documents.jsonl").exists()

    before = verify_index(stack.index.root)
    # Destroy the live state (index + one metadata row gone).
    import shutil

    shutil.rmtree(stack.index.root)
    victim = stack.store.all_documents()[0]
    with stack.engine.begin() as conn:
        from atlas.ingestion.schema import documents

        conn.execute(documents.delete().where(documents.c.id == victim.id))
    assert stack.store.count() == 27

    restored = restore(
        target, index_root=stack.index.root, content=stack.content, store=stack.store
    )
    assert restored.documents == 28
    assert restored.verify.ok, restored.verify.problems
    assert stack.store.count() == 28
    assert verify_index(stack.index.root) == before


def test_restore_rejects_non_backup(tmp_path: Path, stack: FixtureStack) -> None:
    assert stack.store is not None and stack.content is not None
    with pytest.raises(ValueError, match="not an ATLAS backup"):
        restore(tmp_path, index_root=stack.index.root, content=stack.content, store=store_of(stack))


def test_backup_refuses_non_empty_target(stack: FixtureStack, tmp_path: Path) -> None:
    assert stack.store is not None and stack.content is not None
    target = tmp_path / "occupied"
    target.mkdir()
    (target / "keep.txt").write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="not empty"):
        backup(target, index_root=stack.index.root, content=stack.content, store=stack.store)


def store_of(stack: FixtureStack):  # type: ignore[no-untyped-def]
    assert stack.store is not None
    return stack.store


def test_cli_verify_exit_codes(stack: FixtureStack, monkeypatch: pytest.MonkeyPatch) -> None:
    from atlas.cli import main

    monkeypatch.setenv("ATLAS_STORAGE__INDEX_DIR", str(stack.index.root))
    assert main(["index", "verify"]) == 0

    segment = stack.index.segment_paths()[0]
    data = bytearray(segment.read_bytes())
    data[-10] ^= 0xFF
    segment.write_bytes(bytes(data))
    assert main(["index", "verify"]) == 1
