# ATLAS Makefile
# Usage: make <target>
# On Windows (PowerShell), targets work the same via `make` (GNU Make) or use `uv run` directly.

VENV ?= .venv
PYTHON := $(VENV)/Scripts/python.exe
PIP := $(VENV)/Scripts/pip.exe

.PHONY: all install lint format test db-up db-down migrate migrate-down eval bench demo clean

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

bench:
	@echo "Benchmark harness arrives in Phase 10 (see docs/PLAN.md)."

demo:
	@echo "Demo mode arrives in Phase 6 (see docs/PLAN.md)."

clean:
	rm -rf $(VENV) .pytest_cache .mypy_cache .ruff_cache htmlcov .coverage
