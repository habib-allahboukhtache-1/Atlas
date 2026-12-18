"""Loader factory (Phase 1).

``default_loaders()`` returns the loaders tried, in order, when ingesting a
file. First ``can_load()`` wins; the order matters only if extensions ever
overlap (they do not today).
"""

from atlas.ingestion.loaders.base import ExtractionError, LoadedDocument, Loader, RawItem
from atlas.ingestion.loaders.html_loader import HtmlLoader
from atlas.ingestion.loaders.pdf_loader import PdfLoader
from atlas.ingestion.loaders.scifact_loader import SciFactLoader
from atlas.ingestion.loaders.text_loader import TextLoader

__all__ = [
    "ExtractionError",
    "HtmlLoader",
    "LoadedDocument",
    "Loader",
    "PdfLoader",
    "RawItem",
    "SciFactLoader",
    "TextLoader",
    "default_loaders",
]


def default_loaders() -> list[Loader]:
    """The standard Phase-1 loader set."""
    return [
        TextLoader("markdown"),
        TextLoader("plain"),
        HtmlLoader(),
        SciFactLoader(),
        PdfLoader(),
    ]
