# ATLAS worker image (Phase 8). The API runs on the host in dev;
# this image exists so `docker compose up worker` can run `atlas worker`
# against Redis + PostgreSQL.
FROM python:3.12-slim

WORKDIR /app

COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --no-cache-dir -e .

# Data (content, index, crawl state) is mounted by compose.
ENTRYPOINT ["atlas"]
CMD ["worker"]
