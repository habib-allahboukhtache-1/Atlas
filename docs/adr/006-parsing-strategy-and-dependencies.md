# ADR 006: Parsing Strategy and Loader Dependencies

## Context
Phase 1 loaders must produce one identical document model from four input
families: Markdown/plain text, HTML, benchmark JSONL, and PDF. PLAN.md allows
parsing/PDF-extraction libraries but discourages unnecessary dependencies.
A known pitfall is deciding "what is the title" differently per loader.

## Decision

### Dependencies
| Family | Approach | New dependency? |
| --- | --- | --- |
| Markdown / plain text | stdlib only; headings from ATX `#` lines | No |
| HTML | stdlib `html.parser` (HTMLParser subclass) extracting body text + `h1`–`h6` headings | No |
| Benchmark JSONL | stdlib `json` (SciFact schema: `_id`, `title`, `text`, optional `metadata`) | No |
| PDF | `pypdf>=4` for text extraction | **Yes: pypdf** |

**Why pypdf:** pure-Python, no native build step (works identically on
Windows, Linux CI, Docker), actively maintained, permissive license. PDF text
extraction by hand is a research project, not a phase task; PLAN.md explicitly
sanctions a PDF extraction library. Alternative `pdfplumber` drags in
`pdfminer.six` + Pillow for marginal v1 benefit; parking-lotted.

### Single title policy (fixes the per-loader pitfall)
Every loader emits `title: str | None` using exactly one rule, documented and
tested per loader:

1. **Markdown:** first ATX heading (`# …`) in the document, else `None`.
2. **Plain text:** `None` (never guess from the first line).
3. **HTML:** `<title>` element text if present and non-empty, else first
   `<h1>`, else `None`.
4. **JSONL:** the dataset's explicit `title` field if present, else `None`.
5. **PDF:** `None` in v1 (PDF metadata titles are unreliable; first-page
   heading heuristics are parking-lotted).

The pipeline never invents a title; the UI/API layer (Phase 6) decides how to
display `None`.

### Raw bytes are sacred
The pipeline always persists the untouched original bytes to the content
store before any parsing. A loader failure loses nothing.

## Consequences
- **Positive:** one new dependency total; deterministic, testable loaders;
  explicit title semantics documented and unit-tested.
- **Negative:** stdlib HTML extraction is basic (no CSS-aware boilerplate
  removal — that is Phase 2); PDF title extraction deferred.
