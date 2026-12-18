"""Fixed field IDs for the index (docs/index-format.md § 5, ADR 008).

Fields are indexed separately: a term's postings are per-field, so ``cat``
in the title and ``cat`` in the body are distinct dictionary entries with
distinct per-field document lengths. The IDs are frozen by the format spec
and stored as ``u8`` in segment files.
"""

from __future__ import annotations

from typing import Final

# Field name -> wire ID. Never renumber: the IDs are part of format v1.
FIELD_TO_ID: Final[dict[str, int]] = {
    "title": 1,
    "headings": 2,
    "body": 3,
    "url": 4,
    "metadata": 5,
}

ID_TO_FIELD: Final[dict[int, str]] = {fid: name for name, fid in FIELD_TO_ID.items()}

# Sorted wire IDs, used when writing the documents/stats sections.
FIELD_IDS: Final[tuple[int, ...]] = tuple(sorted(FIELD_TO_ID.values()))
