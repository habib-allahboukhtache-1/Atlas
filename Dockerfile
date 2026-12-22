# ATLAS worker image (Phase 8, hardened in Phase 10).
#
# - Base pinned BY DIGEST (not a floating tag): rebuilds are reproducible
#   and a base-image change is a deliberate, reviewable bump.
# - Runs as a non-root user.
FROM python:3.13-slim@sha256:168d3a5d10f2152f8e8d77b6843ac82c22a846cfefeef7afdf9aa630404e82a7

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
# The bundled sample corpus (the demo profile ingests it) + migrations.
COPY benchmarks ./benchmarks
COPY migrations ./migrations
COPY alembic.ini ./alembic.ini
RUN pip install --no-cache-dir -e .

# Non-root runtime user; /app data dirs are mounted by compose.
RUN useradd --create-home --uid 10001 atlas \
    && chown -R atlas:atlas /app
USER atlas

ENTRYPOINT ["atlas"]
CMD ["worker"]
