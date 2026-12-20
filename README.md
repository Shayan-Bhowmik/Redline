# Redline

A private GitHub App that reviews infrastructure and pipeline changes in pull requests: Terraform, GitHub Actions workflows, Dockerfiles, hardcoded secrets and a few Python security patterns. It posts inline comments on the changed lines and a summary, and has a web dashboard for repositories, settings, review history and analytics.

Rule-based (25 rules, no AI), measured on a labeled corpus at **100% precision and 96% recall** ([evaluation report](docs/evaluation/report.md)). Runs at **zero cost**: FastAPI in Docker on Render (free), Supabase Postgres (free) and a static Next.js dashboard on Vercel (Hobby).

- Live dashboard: https://redline-dashboard-alpha.vercel.app
- Static demo, works even when the backend is asleep or down: https://redline-dashboard-alpha.vercel.app/demo/
- Example reviews: pull requests #8 to #11 in [redline-sandbox](https://github.com/Shayan-Bhowmik/redline-sandbox/pulls)

## How it works

```mermaid
flowchart LR
  subgraph GitHub
    PR[Pull request] -- webhook --> GH((GitHub))
  end
  subgraph Render["Render (free): one container"]
    WH["POST /webhook<br/>HMAC check, replay check"]
    W["Worker thread<br/>fetch diff, run analyzers,<br/>post review"]
    API["Dashboard API<br/>bearer token, CORS,<br/>tenant isolation"]
  end
  subgraph Supabase["Supabase Postgres (free)"]
    DB[("jobs, deliveries,<br/>reviews, findings, users<br/>role redline_app + RLS")]
  end
  subgraph Vercel["Vercel (Hobby)"]
    UI["Static dashboard<br/>Next.js export"]
  end
  GH -- signed delivery --> WH
  WH -- queue job --> DB
  DB -- claim job --> W
  W -- "installation token:<br/>read files, post review" --> GH
  W -- store review --> DB
  Browser((Browser)) --> UI
  Browser -- "GitHub sign-in, then API calls" --> API
  API --> DB
```

1. GitHub sends a signed `pull_request` webhook. The API checks the HMAC signature over the raw body and the delivery ID, filters the event, and stores a job in Postgres (answering within GitHub's 10 seconds).
2. A worker thread in the same process claims the job, gets a 1-hour installation token with the app's private key, and reads the pull request's changed files.
3. The analyzers parse each file (never run it): secrets, workflows, Terraform, Dockerfiles, Python. Only findings on changed lines are kept, de-duplicated, capped and redacted.
4. The worker posts one review with inline comments and a summary, resolves threads whose problem is fixed, and stores the review for the dashboard.
5. The dashboard is static files on Vercel. Users sign in with GitHub (the app's own OAuth flow, PKCE); the API returns only repositories the user can see on GitHub.

Cold starts: Render's free service sleeps after 15 minutes. Webhooks that arrive while it wakes are recovered by redelivering failed deliveries on startup ([deploy.md](docs/deploy.md#cold-starts-p6-08)), and the dashboard shows "Waking the server" instead of an error.

**Delivery pipeline:** every pull request runs lint, types and tests (backend and dashboard), an image build with hadolint, Grype and an SBOM, CodeQL, gitleaks and dependency audits. A merge publishes the image to GHCR, signs it keylessly with cosign, and deploys to Render and Vercel only after the owner approves in a protected environment. Rollback is a manual workflow.

## Quick start: run the tests (about 10 minutes)

Needs Git, [uv](https://docs.astral.sh/uv/) and Node.js (CI uses Node 26). No accounts or secrets are needed for tests; GitHub is mocked and the database is SQLite.

```bash
git clone https://github.com/Shayan-Bhowmik/Redline.git && cd Redline

cd apps/backend
uv sync                        # installs Python 3.12 if needed, creates .venv from uv.lock
uv run pytest                  # about 650 tests, under a minute
uv run python scripts/evaluate.py --no-save   # rule precision table on the labeled corpus

cd ../dashboard
npm ci
npm test                       # Vitest unit tests
npm run build                  # static site in out/
```

## Repository layout

| Path | Contents |
|---|---|
| `apps/backend` | Python 3.12 FastAPI service (package `src/redline`): webhook, job queue, worker, analyzers, API, migrations |
| `apps/dashboard` | Next.js static-export dashboard and landing page ([its README](apps/dashboard/README.md)) |
| `sandbox` | Deliberately insecure sample changes for demo pull requests |
| `infra/github` | Terraform for this repository's branch protection and deploy environment |
| `docs` | Design records and guides (below) |
| `.github/workflows` | CI, security scans, deploys, rollback, keep-alive and uptime checks |

Where to look in the backend: `main.py` (app, webhook), `signature.py`, `events.py`, `jobs.py` and `worker.py` (queue), `github_app.py` (app auth), `review.py` and `analyzers/` (rules), `comments.py`, `threads.py` and `summary.py` (posting), `auth.py` and `api.py` (dashboard API).

## Documentation

| Document | What it covers |
|---|---|
| [docs/adr/](docs/adr/) | Architecture decisions: stack, zero cost, rule catalog, sign-in, job queue, database access, deploy pipeline |
| [docs/analyzers.md](docs/analyzers.md) | Every rule: what it detects and where it reports |
| [docs/configuration.md](docs/configuration.md) | `.redline.yml`, presets, limits, API endpoints |
| [docs/evaluation/report.md](docs/evaluation/report.md) | Precision and recall per rule, before and after tuning |
| [docs/security-config.md](docs/security-config.md) | App permissions, every secret and where it lives, database role and RLS, CORS and headers |
| [docs/threat-model.md](docs/threat-model.md) | STRIDE threats with mitigations and accepted risks |
| [docs/redeploy.md](docs/redeploy.md) | Recreate the hosted setup from scratch, step by step |
| [docs/deploy.md](docs/deploy.md) | Render, Vercel, approval-gated deploys, previews, rollback |
| [docs/runbook.md](docs/runbook.md) | What to do when something breaks |
| [docs/testing.md](docs/testing.md) | Test layout and CI jobs |
| [docs/local-webhooks.md](docs/local-webhooks.md), [docs/end-to-end.md](docs/end-to-end.md) | Real webhooks locally, the recorded end-to-end run, dogfooding |

## Local development

Copy `.env.example` to `.env` (git-ignored) and fill in your own values. The development GitHub App and webhook tunnel are described in [docs/local-webhooks.md](docs/local-webhooks.md).

### Backend

```bash
cd apps/backend
uv run ruff check && uv run ruff format --check && uv run mypy && uv run pytest
uv run alembic upgrade head    # DATABASE_URL, default sqlite:///./redline.db
uv run --env-file ../../.env uvicorn redline.main:app --host 127.0.0.1 --port 8000
uv run pre-commit install      # ruff, mypy and pytest on every commit
```

The server refuses to start while a required setting is missing or malformed and names it. Release notes for merged pull requests, grouped into Features, Fixes, Docs and Chores by label or title prefix (`feat:`, `fix(api):`): `uv run python scripts/release_notes.py --since 2026-12-19` (public GitHub API, no credentials; add `--until` and `--repo owner/name` as needed). Check the GitHub App credentials (prints no tokens): `uv run --env-file ../../.env python scripts/list_repos.py`.

### Local stack with Postgres: one command

Needs Docker running and `uv`. From the repository root, in PowerShell or any shell:

```bash
uv run --directory apps/backend python scripts/stack.py start   # build and start Postgres, migrations, API; waits for /health
uv run --directory apps/backend python scripts/stack.py stop    # stop; the database is kept
uv run --directory apps/backend python scripts/stack.py reset   # delete the local database, then start fresh
```

`start` creates `.env` from `.env.example` on the first run and fills every empty local-only value (database password, token secret, webhook secret, a throwaway private key) with random values made on your machine; it never changes a value you set and never prints one. The API then runs at `http://127.0.0.1:8000` (Postgres is not published). With those generated values, sign-in and real GitHub events do not work, and the log shows `redelivery pass failed ... 401 Unauthorized` every 5 minutes (GitHub does not know the throwaway key): put your development app's values in `.env` for that ([docs/local-webhooks.md](docs/local-webhooks.md)), then `start` again. Logs: `docker compose logs -f api`.

The stack is `compose.yaml`: Postgres 17, a one-off `alembic upgrade head`, then the API from the production image (`apps/backend/Dockerfile`: two stages on `python:3.12-slim` pinned by digest, dependencies from `uv.lock`, non-root user 10001, one process, health check on `/health`).

### Dashboard

```bash
cd apps/dashboard
cp .env.example .env.local     # NEXT_PUBLIC_API_URL=http://127.0.0.1:8000
npm ci
npm run dev                    # http://localhost:3000
npm run lint && npm run typecheck && npm test && npm run build
```

After changing an API route or response model, regenerate the spec and client types (CI fails while they are stale): `cd apps/backend && uv run python scripts/export_openapi.py`, then `cd ../dashboard && npm run api:generate`.

After changing a rule, its message or `sandbox/demos/`, regenerate the static demo's data (CI fails while it is stale): `cd apps/backend && uv run python scripts/export_demo.py`.

## Deploy it yourself

[docs/redeploy.md](docs/redeploy.md) recreates the hosted setup from scratch, in order, with a check after each step: Supabase (database, migrations, the `redline_app` role), the GitHub App, Render, Vercel, a first review, then approval-gated deploys. About 2 hours, all on free plans. **Never add a payment method** to Render, Supabase or Vercel; if a signup asks for a card, stop.

## Cost

| Service | Plan | What Redline uses | What happens at a limit |
|---|---|---|---|
| Render | Free web service | 512 MB, 0.1 CPU, sleeps after 15 min idle; 750 instance hours a month per workspace | Without a payment method, services are suspended until next month instead of billed |
| Supabase | Free | 500 MB database; pauses after 1 week idle (a daily keep-alive prevents it); no backups | Restricted, not billed |
| Vercel | Hobby | Static files and previews | Features pause; no billing on Hobby |
| GitHub | Free (public repository) | Actions minutes, GHCR, CodeQL, secret scanning | Free for public repositories |
| Sigstore | Public good service | Keyless image signing | Free |

Provider limits and terms were read on 2026-12-17 to 2026-12-19 and change over time; check them before relying on them ([ADR-002](docs/adr/ADR-002-zero-cost-guardrails.md)).

## Limitations

- **Single instance by design.** The worker is a thread and rate limits live in memory, so it runs as one process; scaling out needs a shared rate limiter.
- **Cold starts.** The first request after 15 idle minutes takes about a minute; reviews arrive late but are not lost.
- **Free-tier terms.** Render and Vercel free plans are for personal, non-commercial use; Supabase Free has no backups. Not meant for production use by others.
- **Rules, not understanding.** 25 deterministic rules for known patterns: no data-flow analysis, AWS only for Terraform resources, one file at a time. Values computed at runtime (`var.x`, `shell=flag`) are unknown and not reported. See the [evaluation report](docs/evaluation/report.md) for what is missed.
- **Reviews only changed lines** of `opened`, `synchronize` and `reopened` pull requests; up to 30 reviews per repository per day and 10,000 changed lines per review.
- **Render builds from Git**, so the signed GHCR image proves what CI built and scanned, not byte-for-byte what runs ([ADR-007](docs/adr/ADR-007-deploy-pipeline.md)).
- Accepted security risks are listed in the [threat model](docs/threat-model.md#accepted-risks-summary).

## License

[Apache License 2.0](LICENSE)
