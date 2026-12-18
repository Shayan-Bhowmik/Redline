# Running the backend tests

All commands run from `apps/backend`.

## SQLite (default)

```
uv run pytest
```

Each database test gets a new SQLite file.

## Postgres

Set `TEST_POSTGRES_URL` to run every database test on Postgres instead. CI runs the suite both ways, with a Postgres 17 service container.

Coverage (P7-01): `uv run pytest --cov` prints line coverage for `src/redline` and fails below 95% (`[tool.coverage.report] fail_under` in `pyproject.toml`; it was 99% when set). CI runs the SQLite pass with coverage.

CI (`.github/workflows/ci.yml`, every pull request and every push to `main`, read-only token except the publish job): backend (ruff, format, mypy, pytest on SQLite with coverage, pytest on Postgres), API client (spec and generated types up to date), dashboard (lint, type check, vitest, static build), image (hadolint, build, Grype scan, SBOM), and on `main` only, publish to GHCR (see security-config.md). Never rename a job: branch protection matches required checks by job name. Security scans (CodeQL, gitleaks, pip-audit, npm audit) are in `security.yml`; see security-config.md. uv and npm downloads are cached. Every action is pinned to a full commit SHA; to update one, look up the new tag's commit and change the SHA and the `# vX.Y.Z` comment together.

Before each database test, the fixture runs `DROP SCHEMA public CASCADE`. **Only ever point this at a throwaway database, never at Supabase.**

1. Start a throwaway Postgres 17 container. It listens only on this machine, on port 5433. The image is pinned to the same digest as CI.
   ```
   docker run --rm -d --name redline-test-pg -e POSTGRES_USER=redline -e POSTGRES_PASSWORD=redline-test -e POSTGRES_DB=redline_test -p 127.0.0.1:5433:5432 postgres:17-alpine@sha256:69bacad2d537e24ac7f3e54cf875c3f0c2e8a985a40db3f63d27ab777748cd67
   ```
   The password is a fixed test value for this throwaway container, not a secret.
2. Run the suite against it. In PowerShell:
   ```
   $env:TEST_POSTGRES_URL = "postgresql+psycopg://redline:redline-test@127.0.0.1:5433/redline_test"; uv run pytest; Remove-Item Env:TEST_POSTGRES_URL
   ```
3. Stop the container (`--rm` deletes it):
   ```
   docker stop redline-test-pg
   ```

A few tests always use SQLite on purpose, for example the SQLite foreign-key test. The Postgres run also exercises the job queue's real `FOR UPDATE SKIP LOCKED` claim (`test_concurrent_workers_never_claim_the_same_job`).

Supabase's docs don't say which major version new projects get. They list 15 and 17 as supported, and 17 as the newer line. Check the version under Project Settings → General when the project is created (P6), and change the image here and in CI if it differs.
