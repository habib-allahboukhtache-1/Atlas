"""PDF loader via pypdf (Phase 1, ADR 006).

Rules:
- One document per PDF file; pages are joined with a blank line.
- Title policy (ADR 006): always ``None`` in v1 — PDF metadata titles are
  unreliable and first-page heading heuristics are parking-lotted.
- A PDF with no extractable text raises ``ExtractionError`` (the pipeline
  records ``extraction_status = failed``); silent empty documents would hide
  scanned-PDF problems.
"""

from __future__ import annotations

import io
from typing import TYPE_CHECKING, Final

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from atlas.ingestion.loaders.base import ExtractionError, LoadedDocument, RawItem
from atlas.ingestion.models import ContentKind

if TYPE_CHECKING:
    from pathlib import Path

PDF_EXTENSIONS: Final[frozenset[str]] = frozenset({".pdf"})
PAGE_SEPARATOR: Final = "\n\n"


class PdfLoader:
    """Loads PDF files, extracting text page by page."""

    content_kind = ContentKind.PDF
    source_system = "file"

    def can_load(self, path: Path) -> bool:
        return path.suffix.lower() in PDF_EXTENSIONS

    def load(self, path: Path, raw: bytes) -> list[RawItem]:
        try:
            reader = PdfReader(io.BytesIO(raw))
            if reader.is_encrypted:
                raise ExtractionError(f"{path}: encrypted PDFs are not supported in v1")
            pages = [page.extract_text() or "" for page in reader.pages]
        except ExtractionError:
            raise
        except (PdfReadError, OSError, ValueError) as exc:
            raise ExtractionError(f"{path}: PDF parsing failed ({exc})") from exc

        body = PAGE_SEPARATOR.join(page.strip() for page in pages).strip()
        if not body:
            raise ExtractionError(f"{path}: no extractable text (scanned PDF?)")

        loaded = LoadedDocument(title=None, body=body, headings=[])
        return [RawItem(canonical_source=str(path), loaded=loaded, raw=raw)]
