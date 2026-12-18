"""Generate the deterministic sample corpus used by the Phase 1 exit gate.

Usage:  python scripts/make_sample_corpus.py [--out examples/corpus]

Every file is produced from fixed literals (no randomness, no timestamps), so
the corpus is byte-identical on every run — re-importing it must therefore be
idempotent by construction. The PDF is built byte-by-byte with the same
minimal-PDF technique as tests/test_pdf_loader.py, so no binary fixture is
needed and the result is fully reviewable.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

ATLAS_MD = """# Atlas Ingestion Guide

Atlas ingests documents in small, testable steps. Every raw file is kept
exactly as it arrived, and a SHA-256 hash of the raw bytes decides whether
an import changed anything.

## Idempotency

Importing the same corpus twice must change nothing the second time. The
pipeline compares content hashes and skips identical documents entirely.

## Content Types

Markdown, plain text, HTML, SciFact JSONL and PDF all load into one
document model. Loaders differ only in how they find the title and the
main text.
"""

NOTES_TXT = """Field notes on search engines.

An inverted index maps terms to the documents that contain them, together
with positions. From there, Boolean queries, TF-IDF weights and BM25
scoring build on the same postings.

The design rule for Atlas: implement the retrieval core ourselves, and
borrow libraries only for the edges of the system.
"""

PAGE_HTML = """<!DOCTYPE html>
<html>
  <head>
    <title>Ranking Fundamentals</title>
  </head>
  <body>
    <h1>Ranking Fundamentals</h1>
    <p>BM25 scores a document for a query using term frequency
    saturation and document length normalization.</p>
    <h2>Saturation</h2>
    <p>Extra occurrences of a term matter less and less; the k1
    parameter controls how quickly the score saturates.</p>
    <h2>Length normalization</h2>
    <p>The b parameter controls how much long documents are penalized.</p>
  </body>
</html>
"""

CLAIMS: list[dict[str, object]] = [
    {
        "_id": "sample-1",
        "title": "Inverted indexes dominate text retrieval",
        "text": "Almost every production text search system is built on an "
        "inverted index mapping terms to posting lists.",
        "metadata": {"venue": "Sample Venue", "authors": ["A. Researcher", "B. Scientist"]},
    },
    {
        "_id": "sample-2",
        "title": "BM25 remains a strong baseline",
        "text": "BM25 with tuned k1 and b parameters is a robust, "
        "hard-to-beat baseline for lexical ranking.",
        "metadata": {"venue": "Sample Venue", "authors": ["C. Verifier"]},
    },
    {
        "_id": "sample-3",
        "title": "Evaluation requires judged queries",
        "text": "Ranking quality is measured with queries and relevance "
        "judgments, using metrics such as NDCG, MAP and MRR.",
        "metadata": {"venue": "Sample Lab", "authors": ["D. Evaluator"]},
    },
]


def build_pdf(text_lines: list[str]) -> bytes:
    """Minimal valid one-page PDF 1.4 (same builder as the loader tests)."""
    content_ops = ["BT", "/F1 12 Tf", "72 720 Td", "14 TL"]
    for line in text_lines:
        escaped = line.replace("\\", r"\\").replace("(", r"\(").replace(")", r"\)")
        content_ops.append(f"({escaped}) Tj T*")
    content_ops.append("ET")
    stream = "\n".join(content_ops).encode("latin-1")

    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
        b"/Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length " + str(len(stream)).encode() + b" >>\nstream\n" + stream + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]

    out = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for i, body in enumerate(objects, start=1):
        offsets.append(len(out))
        out += f"{i} 0 obj\n".encode() + body + b"\nendobj\n"
    xref_pos = len(out)
    out += f"xref\n0 {len(objects) + 1}\n".encode()
    out += b"0000000000 65535 f \n"
    for off in offsets:
        out += f"{off:010d} 00000 n \n".encode()
    out += (
        f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n"
    ).encode()
    return bytes(out)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", default="examples/corpus", type=Path)
    args = parser.parse_args()
    out: Path = args.out
    out.mkdir(parents=True, exist_ok=True)

    (out / "atlas.md").write_text(ATLAS_MD, encoding="utf-8", newline="\n")
    (out / "notes.txt").write_text(NOTES_TXT, encoding="utf-8", newline="\n")
    (out / "ranking.html").write_text(PAGE_HTML, encoding="utf-8", newline="\n")
    lines = [json.dumps(claim, ensure_ascii=False) for claim in CLAIMS]
    (out / "claims.jsonl").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    (out / "abstract.pdf").write_bytes(
        build_pdf(
            [
                "Atlas Sample Abstract",
                "This short paper describes a from-scratch search engine",
                "with an inverted index, BM25 ranking and honest evaluation.",
            ]
        )
    )
    print(f"wrote 5 files to {out}")


if __name__ == "__main__":
    main()
