# syntax=docker/dockerfile:1.7
ARG PYTHON_VERSION=3.12
FROM python:${PYTHON_VERSION}-slim AS build
ARG PIP_INDEX_TOKEN
RUN --mount=type=secret,id=pip_token \
    PIP_INDEX_URL="https://$(cat /run/secrets/pip_token)@pypi.example.com/simple" \
    pip wheel --wheel-dir /wheels .

FROM python:3.12.8-slim@sha256:2b0079146a74e23bf4ae8f6a28e1b484c6292f6fb904cbb51825b4a19812fcd8
ADD --checksum=sha256:9b8c6a3f1d2e4f5a6b7c8d9e0f1a2b3c4d5e6f7a8b9c0d1e2f3a4b5c6d7e8f9a \
    https://github.com/krallin/tini/releases/download/v0.19.0/tini /tini
COPY --from=build /wheels /wheels
RUN pip install --no-index /wheels/* && useradd --uid 10001 worker
ENV WORKER_CONCURRENCY=4 \
    TOKEN_REFRESH_ENABLED=true \
    SECRET_KEY_FILE=/run/secrets/app_key
USER worker
ENTRYPOINT ["/tini", "--", "python", "-m", "worker"]
