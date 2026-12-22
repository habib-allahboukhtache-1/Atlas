# ATLAS Makefile
# Usage: make <target>
# On Windows (PowerShell), targets work the same via `make` (GNU Make) or use `uv run` directly.

VENV ?= .venv
PYTHON := $(VENV)/Scripts/python.exe
PIP := $(VENV)/Scripts/pip.exe

.PHONY: all install lint format test db-up db-down migrate migrate-down eval bench demo clean dev dev-api dev-frontend sample-data load smoke

all: lint test

$(VENV):
	python -m venv $(VENV)

install: $(VENV)
	$(PIP) install --upgrade pip
	$(PIP) install -e ".[dev]"

lint:
	$(VENV)/Scripts/ruff.exe check src tests
	$(VENV)/Scripts/ruff.exe format --check src tests
	$(VENV)/Scripts/mypy.exe

format:
	$(VENV)/Scripts/ruff.exe check --fix src tests
	$(VENV)/Scripts/ruff.exe format src tests

test:
	$(VENV)/Scripts/pytest.exe

db-up:
	docker compose -f docker-compose.dev.yml up -d

db-down:
	docker compose -f docker-compose.dev.yml down

migrate:
	$(VENV)/Scripts/alembic.exe upgrade head

migrate-down:
	$(VENV)/Scripts/alembic.exe downgrade base

eval:
	$(PYTHON) scripts/download_benchmark.py
	$(PYTHON) scripts/build_scifact_benchmark.py
	$(PYTHON) scripts/run_phase5_baseline.py

# Phase 10: repeatable, machine-stamped benchmarks. Real runs only;
# a size that does not fit the machine is skipped and the report says so.
# Override: make bench BENCH_ARGS="--sizes 1000 --with-semantic"
BENCH_ARGS ?= --sizes 1000,10000
bench:
	$(PYTHON) scripts/benchmark.py $(BENCH_ARGS)

# Phase 6 dev setup: `make dev` runs the sample-data backend
# (scripts/sample_api.py over the fixture corpus, port 8000) and
# the frontend (port 3000). CORS origins come from the environment
# (ATLAS_API__CORS_ORIGINS, JSON list; default localhost:3000 only).
# The Windows-flavored recipes match the rest of this Makefile;
# Unix equivalent: `python scripts/sample_api.py & cd frontend && npm run dev`.
dev:
	start /B "" $(PYTHON) scripts/sample_api.py
	$(MAKE) dev-frontend

dev-api:
	$(PYTHON) scripts/sample_api.py

dev-frontend:
	cd frontend && npm run dev

# Build the persistent sample stack under data/sample/ (git-ignored)
# without serving: SQLite store + content + real rebuilt index.
sample-data:
	$(PYTHON) scripts/sample_api.py --build-only --sample-dir data/sample

# Phase 8: crawl the bundled fake site end to end (never the internet)
# and search the result - no Docker, no network needed.
demo:
	$(PYTHON) scripts/demo_crawl.py

# Phase 9: exercise the dashboards with clearly labeled SYNTHETIC
# traffic against a running API (`make dev` in another terminal).
# Override: make load LOAD_ARGS="--rate 5 --duration 60 --click-rate 0.2"
LOAD_ARGS ?= --rate 2 --duration 20 --methods bm25,hybrid --click-rate 0.2
load:
	$(PYTHON) scripts/load_traffic.py $(LOAD_ARGS)

# Phase 11 addendum: end-to-end smoke against a running deployment.
# Tolerates cold starts (free hosting sleeps), checks health/ready, a
# public search, and that the admin surface refuses unauthenticated
# callers. URL is required; an optional read-only token adds the
# demo-mode write check (SMOKE_ADMIN_TOKEN=...).
#   make smoke URL=https://your-space.hf.space
URL ?=
smoke:
	$(PYTHON) scripts/smoke.py $(if $(URL),--url $(URL),) $(SMOKE_ARGS)

clean:
	rm -rf $(VENV) .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage
