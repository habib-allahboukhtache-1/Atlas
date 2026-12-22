# Contributing to ATLAS

ATLAS is a from-scratch IR engine (Python core + Next.js frontend). This
guide is about working *in* the repo; the architecture itself is
documented in `docs/architecture.md`.

## Setup

Prerequisites: Python 3.11+ (3.13 recommended), Node 20+, and optionally
Docker for PostgreSQL/Qdrant/Redis.

```powershell
# Python
python -m venv .venv
.\.venv\Scripts\pip.exe install -e ".[dev]"
# optional extras
.\.venv\Scripts\pip.exe install -e ".[semantic]"   # embeddings + Qdrant
.\.venv\Scripts\pip.exe install -e ".[eval]"       # sweep heatmaps
.\.venv\Scripts\pip.exe install -e ".[crosscheck]" # metric cross-check tests

# Frontend
cd frontend; npm install
```

On Unix the venv paths are `.venv/bin/...` and the Makefile variables
can be overridden (`make test VENV=.venv` works when the binaries live in
`bin/` - the recipes use `$(VENV)/Scripts`; set `PYTHON`/`PIP` explicitly
on Unix).

## The rules this repo enforces

1. **From scratch first**: the IR core (index, compression, evaluators,
   scoring, fusion, metrics) is ours. External libraries are allowed
   only for HTTP, parsing, PDF, embeddings, vector storage, queues and
   UI. A PR that imports a search library into `src/` is rejected.
2. **Tests first for algorithms**: every ranking/index algorithm is
   validated against hand-computed reference values
   (`docs/reference-example.md`, test docstrings).
3. **No invented numbers**: every benchmark/latency/quality number in
   docs comes from a real run, stored under `docs/benchmarks/`.
4. **Never weaken tests**: fix the defect, not the assertion.
5. **Strict typing**: `mypy --strict` over `src` and `tests`; `ruff` for
   lint and format.

## Everyday commands

```powershell
make test     # pytest
make lint     # ruff check + format --check + mypy
make eval     # SciFact evaluation pipeline (downloads data once)
make bench    # performance benchmarks (writes docs/benchmarks/)
make demo     # local crawl of the fake site + search, no Docker needed
make dev      # sample API + frontend
```

## Workflow

- Small commits, conventional prefixes (`feat(scope):`, `fix(scope):`,
  `docs:`, `test:`), push after each green chunk.
- A decision that is structural/mathematical goes into `docs/adr/` (next
  number), a formula into `docs/algorithms/`.
- Deferred ideas go to `docs/roadmap.md`, not into the current change.
- Run `make lint test` before pushing; CI runs the same checks plus the
  frontend build and Playwright.

## Reporting security issues

See `docs/security.md` - please do not open a public issue for a
vulnerability; the contact in that document is the route.
