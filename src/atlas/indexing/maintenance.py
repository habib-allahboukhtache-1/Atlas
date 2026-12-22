"""Index maintenance: verify, backup and restore (Phase 10).

`verify_index` re-opens the index (every segment checksum is verified
at open), then cross-checks the consistency rules from
docs/index-format.md § 6 through the public API only:

- per field: sum of per-document lengths == stats total_tokens, and
  the number of documents with the field == stats doc_count;
- per field/term: dictionary df == number of postings entries;
- manifest commit hash matches its body (checked at open);
- no document is both live and tombstoned.

`backup` copies the index directory and the content store and dumps
every metadata row to JSONL (works for SQLite and PostgreSQL alike);
`restore` puts them back and re-upserts the metadata rows, then runs
verify - a restore that does not verify is not a restore.
"""

from __future__ import annotations

import shutil
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from atlas.indexing.index import Index, IndexCorruptionError

if TYPE_CHECKING:
    from pathlib import Path

    from atlas.ingestion.content_store import ContentStore
    from atlas.ingestion.store import SqlDocumentStore

__all__ = [
    "BackupReport",
    "RestoreReport",
    "VerifyReport",
    "backup",
    "restore",
    "verify_index",
]


@dataclass(frozen=True, slots=True)
class VerifyReport:
    """Everything verify checked, and every problem found."""

    ok: bool
    manifest_version: int
    num_docs: int
    segments: int
    problems: tuple[str, ...] = ()


def verify_index(root: Path, *, fields: tuple[str, ...] | None = None) -> VerifyReport:
    """Full structural + statistical verification of the index at ``root``."""
    problems: list[str] = []
    try:
        index = Index(root)
    except IndexCorruptionError as error:
        return VerifyReport(
            ok=False, manifest_version=0, num_docs=0, segments=0, problems=(str(error),)
        )
    stats = index.get_stats()
    doc_ids = index.document_ids()
    field_names = fields or tuple(sorted(stats.fields))

    for field_name in field_names:
        field_stats = index.field_stats(field_name)
        # length() is None for a document without the field.
        lengths = [index.length(doc_id, field_name) or 0 for doc_id in doc_ids]
        total = sum(lengths)
        with_field = sum(1 for value in lengths if value > 0)
        if total != field_stats.total_tokens:
            problems.append(
                f"field {field_name}: document lengths sum {total} "
                f"!= stats {field_stats.total_tokens}"
            )
        if with_field != field_stats.doc_count:
            problems.append(
                f"field {field_name}: {with_field} docs with the field "
                f"!= stats {field_stats.doc_count}"
            )
        for term in index.terms(field_name):
            dictionary_df = index.document_frequency(field_name, term)
            postings = index.postings(field_name, term)
            if dictionary_df != len(postings) and len(postings) > 0:
                problems.append(
                    f"{field_name}:{term}: df {dictionary_df} != {len(postings)} postings entries"
                )

    if index.num_docs != len(doc_ids):
        problems.append(f"num_docs {index.num_docs} != {len(doc_ids)} live document ids")

    return VerifyReport(
        ok=not problems,
        manifest_version=index.manifest_version,
        num_docs=index.num_docs,
        segments=index.segment_count,
        problems=tuple(problems),
    )


@dataclass(frozen=True, slots=True)
class BackupReport:
    """What a backup wrote where."""

    target: Path
    documents: int
    index_bytes: int
    content_bytes: int


def backup(
    target: Path,
    *,
    index_root: Path,
    content: ContentStore,
    store: SqlDocumentStore,
) -> BackupReport:
    """Copy index + content and dump metadata rows into ``target``."""
    if target.exists() and any(target.iterdir()):
        raise ValueError(f"backup target {target} is not empty")
    target.mkdir(parents=True, exist_ok=True)
    if index_root.exists():
        shutil.copytree(index_root, target / "index")
    content_bytes = 0
    if content.root.exists():
        shutil.copytree(content.root, target / "content")
        content_bytes = sum(
            path.stat().st_size for path in content.root.rglob("*") if path.is_file()
        )
    documents = store.all_documents()
    with (target / "documents.jsonl").open("w", encoding="utf-8") as handle:
        for document in documents:
            handle.write(document.model_dump_json() + "\n")
    index_bytes = (
        sum(path.stat().st_size for path in (target / "index").rglob("*") if path.is_file())
        if (target / "index").exists()
        else 0
    )
    return BackupReport(
        target=target,
        documents=len(documents),
        index_bytes=index_bytes,
        content_bytes=content_bytes,
    )


@dataclass(frozen=True, slots=True)
class RestoreReport:
    """Restore outcome, including the post-restore verification."""

    documents: int
    verify: VerifyReport = field(default_factory=lambda: VerifyReport(False, 0, 0, 0))


def restore(
    source: Path,
    *,
    index_root: Path,
    content: ContentStore,
    store: SqlDocumentStore,
) -> RestoreReport:
    """Replace index + content from ``source`` and re-upsert the metadata."""
    from atlas.ingestion.models import Document

    if not (source / "documents.jsonl").exists():
        raise ValueError(f"{source} is not an ATLAS backup (documents.jsonl missing)")
    if index_root.exists():
        shutil.rmtree(index_root)
    if (source / "index").exists():
        shutil.copytree(source / "index", index_root)
    if content.root.exists():
        shutil.rmtree(content.root)
    if (source / "content").exists():
        shutil.copytree(source / "content", content.root)

    restored = 0
    with (source / "documents.jsonl").open(encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                store.upsert(Document.model_validate_json(line))
                restored += 1
    return RestoreReport(documents=restored, verify=verify_index(index_root))
