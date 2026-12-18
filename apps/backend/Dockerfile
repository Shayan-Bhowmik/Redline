# syntax=docker/dockerfile:1
# Redline API: FastAPI on uvicorn. Build from apps/backend:  docker build -t redline-api .
# Base images are pinned by digest; update the tag and digest together (docker pull, then
# docker image inspect --format '{{index .RepoDigests 0}}').

# --- build: install the locked dependencies and the app into /app/.venv with uv -----------
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
COPY --from=ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
# Dependencies first, so code changes reuse this layer.
COPY pyproject.toml uv.lock .python-version ./
RUN uv sync --locked --no-dev --no-install-project
COPY src ./src
RUN uv sync --locked --no-dev --no-editable

# --- runtime: the venv, migrations and nothing else; runs as an unprivileged user ----------
FROM python:3.12-slim@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS runtime
# Debian security fixes newer than the pinned base image (P7-02: the scan fails on fixable High).
# shortcut: makes the package set depend on build day; drop it once the base image is rebuilt.
RUN apt-get update \
    && apt-get upgrade -y --no-install-recommends \
    && rm -rf /var/lib/apt/lists/* \
    && groupadd --system --gid 10001 redline \
    && useradd --system --uid 10001 --gid redline --no-create-home --shell /usr/sbin/nologin redline
ENV PATH=/app/.venv/bin:$PATH \
    PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PORT=8000
WORKDIR /app
COPY --from=build /app/.venv /app/.venv
# Alembic reads its settings from pyproject.toml, so migrations run from this image too.
COPY pyproject.toml ./
COPY migrations ./migrations
USER 10001:10001
EXPOSE 8000
# Liveness only (no database); slim has no curl, so Python does the request.
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "-c", "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.environ[\"PORT\"]}/health', timeout=4)"]
# One process: the review worker is a thread inside it (PRD). --workers 1 is explicit because
# uvicorn otherwise takes the count from WEB_CONCURRENCY, which Render sets on new services.
# PORT comes from the host (Render sets it); exec keeps uvicorn as PID 1 to receive SIGTERM.
CMD ["sh", "-c", "exec uvicorn redline.main:app --host 0.0.0.0 --port \"$PORT\" --workers 1"]
