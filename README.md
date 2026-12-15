# Redline

A private GitHub App that reviews infrastructure and pipeline changes in pull requests: Terraform, GitHub Actions workflows, Dockerfiles, hardcoded secrets and a few Python security patterns. It posts inline comments and a summary, and has a web dashboard for repositories, rules, review history and analytics.

Rule-based, no AI in the core. Runs at zero cost: FastAPI in Docker on Render (free), Supabase Postgres (free), and a static Next.js dashboard on Vercel (Hobby).

> Status: under construction.

## Repository layout

| Path | Contents |
|---|---|
| `apps/backend` | Python 3.12 FastAPI service (package `src/redline`): webhook, job queue, analyzers, API |
| `apps/dashboard` | Next.js static-export dashboard and landing page |
| `sandbox` | Deliberately insecure sample files for demos |
| `docs` | ADRs, security configuration, threat model, runbook, evaluation report |
| `.github/workflows` | CI/CD and scheduled workflows |

## Architecture

_Coming in P8-04._

## Local development

Copy `.env.example` to `.env` and fill in your own values; `.env` is never committed.

### Backend (Python 3.12, uv)

```bash
cd apps/backend
uv sync                 # creates .venv on Python 3.12 and installs from uv.lock
uv run ruff check
uv run ruff format --check
uv run mypy
uv run pytest
```

Database: `DATABASE_URL` (default `sqlite:///./redline.db` inside `apps/backend`). Apply migrations with `uv run alembic upgrade head`; create one with `uv run alembic revision -m "..."` (ruff tidies the new file automatically).

Check the GitHub App credentials (lists installations, permissions and repositories; prints no tokens): `uv run --env-file ../../.env python scripts/list_repos.py`.

Measure rule precision on the labeled corpus (prints the table and saves `docs/evaluation/rule-precision.md`; no network, no credentials): `uv run python scripts/evaluate.py`. The corpus and its attribution are in `apps/backend/eval/corpus/`.

Install the git hooks once: `uv run pre-commit install` (runs ruff, mypy and pytest on commit).

Run the API locally: `uv run --env-file ../../.env uvicorn redline.main:app --host 127.0.0.1 --port 8000` (needs `GITHUB_WEBHOOK_SECRET` in the root `.env`). To receive real GitHub webhooks, see [docs/local-webhooks.md](docs/local-webhooks.md).

### Dashboard

The Next.js app comes in P5-02. For now `apps/dashboard` holds the typed API client (P4-07):

- `apps/dashboard/openapi.json`: the API's OpenAPI spec, written by `apps/backend/scripts/export_openapi.py`.
- `apps/dashboard/src/lib/api/schema.d.ts`: types generated from it with `openapi-typescript`. Never edit it by hand.
- `apps/dashboard/src/lib/api/client.ts`: `createApi(baseUrl, token)`, an `openapi-fetch` client typed by those paths.
- `apps/dashboard/src/lib/api/contract.ts`: the fields the screens need from each response, checked by the type checker only.

After changing an API route or response model, regenerate both files and type-check (the backend tests and CI fail while the spec is stale):

```bash
cd apps/backend && uv run python scripts/export_openapi.py
cd ../dashboard && npm ci && npm run api:generate && npm run typecheck
```

## License

[Apache License 2.0](LICENSE)
