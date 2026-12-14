# ADR-001: Technology stack

- **Status:** Accepted
- **Date:** 2026-12-14

## Context

Redline is a GitHub App that reviews infrastructure and pipeline pull requests, plus a dashboard. It is built by one person as a portfolio project and must run at zero cost (see [ADR-002](ADR-002-zero-cost-guardrails.md)). An earlier plan used AWS; it was dropped to remove billing risk.

Constraints:

- Webhooks must be verified and acknowledged quickly; analysis runs in the background.
- Analyzers parse untrusted input (HCL, YAML, Dockerfiles, Python) and must never execute it.
- Everything must be reproducible locally, in CI and in production with the same versions.
- The dashboard must work without a server-rendering runtime and tolerate a sleeping backend.

## Decision

| Area | Choice |
|---|---|
| Backend language | Python 3.12 in a uv-managed venv (`apps/backend/.venv`), pinned by `.python-version` and `uv.lock` |
| API framework | FastAPI on uvicorn, one container holding the API and an in-process worker |
| Database access | SQLAlchemy 2 and Alembic; SQLite locally and in tests, Postgres in production |
| Queue | A Postgres `jobs` table (no separate broker) |
| Database | Supabase Postgres, free plan, used as plain Postgres only (no Supabase Auth, Storage, Realtime or Data API) |
| Backend hosting | Render free web service running the Docker image (`python:3.12-slim`, non-root) |
| Dashboard | Next.js with TypeScript, static export (no SSR), Tailwind, shadcn/ui |
| Dashboard hosting | Vercel Hobby |
| CI/CD | GitHub Actions; images published to GHCR; production deploys behind an approval |

## Alternatives considered

- **AWS (Lambda, SQS, RDS):** strong resume signal, but any misconfiguration can bill a card. Rejected.
- **Node or Go backend:** Python has mature HCL and YAML parsers and the `ast` module for Python rules; one language for the backend keeps scope small.
- **Redis or a hosted queue:** another service to host and keep awake; a Postgres jobs table with `SKIP LOCKED` is durable and free.
- **Next.js with SSR on Vercel:** needs serverless functions and cross-site auth handling; a static export is simpler and cheaper.
- **Supabase's auto-generated Data API:** exposes tables to the public internet if misconfigured; the backend is the only client.

## Consequences

- Render's free service sleeps when idle, so the first webhook after a sleep can be missed. Mitigated by redelivering failed webhooks on startup (P6-08) and a "waking the server" state in the dashboard (P5-03).
- Supabase pauses idle free projects and has no automatic backups. Mitigated by a daily keep-alive (P6-09); data is treated as rebuildable.
- SQLAlchemy keeps the code portable between SQLite and Postgres, but tests must run on both (P4-01) to catch dialect differences.
- One container means the worker shares CPU and memory with the API; acceptable at this scale and revisited only if load demands it.
