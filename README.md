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
| `docs` | ADRs, security configuration, [threat model](docs/threat-model.md), runbook, evaluation report |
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

Measure rule precision on the labeled corpus (prints the table and saves `docs/evaluation/rule-precision.md`; no network, no credentials): `uv run python scripts/evaluate.py`. Results, before and after tuning: [rule-precision evaluation report](docs/evaluation/report.md) (precision 100%, recall 96% on 166 labeled findings). The corpus and its attribution are in `apps/backend/eval/corpus/`.

Install the git hooks once: `uv run pre-commit install` (runs ruff, mypy and pytest on commit).

Run the API locally: `uv run --env-file ../../.env uvicorn redline.main:app --host 127.0.0.1 --port 8000` (needs every required setting from `.env.example` in the root `.env`; the server refuses to start and names any that are missing or malformed). To receive real GitHub webhooks, see [docs/local-webhooks.md](docs/local-webhooks.md).

### Backend container (P6-01)

`apps/backend/Dockerfile` builds the production image: two stages on `python:3.12-slim` (pinned by digest), dependencies installed from `uv.lock` with uv, no dev tools, running as the unprivileged user `redline` (uid 10001). Only `src/`, `migrations/` and the project files are sent to Docker (`.dockerignore` is an allow-list, so `.env` and local databases never enter the image). It listens on `$PORT` (default 8000) and has a Docker health check on `GET /health`, which answers without touching the database. Run it as a single process: the review worker is a thread inside it (the command pins `--workers 1`, since uvicorn would otherwise follow `WEB_CONCURRENCY`). Hosting on Render: [docs/deploy.md](docs/deploy.md).

```bash
cd apps/backend
docker build -t redline-api .
docker run --rm -p 8000:8000 -e DATABASE_URL=sqlite:////tmp/redline.db redline-api   # add the other settings from .env.example
docker run --rm -e DATABASE_URL=... redline-api alembic upgrade head                  # migrations ship in the image
```

Size: 302 MB as `docker image ls` reports it (the base image is 177 MB on the same measure, the app's venv 96 MB), about 67 MiB compressed.

### Local stack with Postgres (P6-02)

`compose.yaml` at the repository root runs Postgres 17, then the migrations, then the API, all from the backend image above. Settings and local secrets come from `.env` (copy `.env.example`; set `POSTGRES_PASSWORD`, letters and digits only). Compose builds `DATABASE_URL` itself, so the SQLite value in `.env` is ignored inside the stack. Postgres is not published to your machine, and the API listens on `http://127.0.0.1:8000`, the same address as `uv run uvicorn`, so the dashboard and the webhook tunnel work unchanged. Stop any local uvicorn on port 8000 first.

```bash
docker compose up --build        # one command up: Postgres, migrations, API (add -d for the background)
docker compose down              # one command down; the database is kept in the redline_pgdata volume
docker compose down -v           # down and delete the database
docker compose logs -f api       # follow the API log
```

`migrate` runs `alembic upgrade head` on every `up` and exits; the API starts only if it succeeded.

### Dashboard

`apps/dashboard` is a Next.js app (TypeScript, Tailwind CSS v4, shadcn/ui) built as a static export: `npm run build` writes plain HTML, CSS and JS to `apps/dashboard/out/`, with no server.

```bash
cd apps/dashboard
npm ci
npm run dev        # http://localhost:3000
npm run lint
npm run typecheck
npm test           # Vitest unit tests
npm run build      # static site in out/
```

The API address is fixed at build time: copy `apps/dashboard/.env.example` to `apps/dashboard/.env.local` and set `NEXT_PUBLIC_API_URL` (default `http://127.0.0.1:8000`, the same host as the API's `API_PUBLIC_URL`: the sign-in cookie only comes back to the host that set it, and `localhost` counts as a different one). The API must list the dashboard origin in `CORS_ALLOWED_ORIGINS` and point `DASHBOARD_URL` at it.

- **Sign-in and sessions** (ADR-004): `/login` sends the browser to the API's GitHub sign-in, `/auth/callback` swaps the one-time code for a 1-hour token, and pages under `/app` redirect to `/login` without one. The token is kept in memory only (`src/lib/session.ts`), so a reload or an expired token means signing in again; a 401 from the API ends the session.
- **Waking the server** (FR-29): every API call goes through `src/lib/api/resilient-fetch.ts`, which gives each attempt 15 s and retries network errors, timeouts and 502/503/504 with backoff for up to 90 s while Render's free service starts. A request still pending after 2.5 s, or one that needed a retry, shows the "Waking the server" banner instead of an error.
- **Overview** (`/app`, P5-04): key numbers for the last 7 days from `GET /usage`, the five newest reviews and the installations with their status, with loading, empty and error states. The API lists reviews per repository only, so the page asks each of the first 20 repositories for its newest five and merges them (`src/lib/overview.ts`).
- **Repositories** (`/app/repos`, P5-05): an on/off switch per repository and a settings page (`/app/repos/settings/?id=N`) for the preset, minimum severity, single rules (listed by `GET /rules`) and ignored paths. Patterns that can never match (`\`, a leading `./`) and settings over 64 KB are caught before saving; problems the API returns (422) are listed above the form. Saving shows a toast. Only repository admins can change anything; others see the settings read-only.
- **Reviews** (`/app/reviews`, P5-06): every review across your repositories from `GET /reviews`, newest first, with repository, status and severity filters that combine and are kept in the address (`?repo_id=3&status=posted&severity=high`), and "Load more" paging. Filters are native selects, so they work by keyboard; after "Load more", focus moves to the first new review.
- **Review detail** (`/app/reviews/detail/?id=…`, P5-07): opened from a row in Reviews. Each finding with severity, rule, file and line, message and fix, a link to that line in the pull request's "Files changed" view on GitHub, and 3 lines of code above and below it, read from GitHub at the reviewed commit by `GET /reviews/{id}/context` (never stored; values that look like secrets are masked). Below them, the summary Redline posted, as stored when it was posted.
- **Analytics** (`/app/analytics`, P5-08): from `GET /usage` (7 or 30 days, UTC days) and `GET /rules`: reviews per day, findings per day for each severity (one small chart per severity on a shared scale, so no chart depends on telling colors apart), and the top 10 rules. Charts are drawn with Recharts; each has a "Show table" switch with the same numbers, a title and a one-sentence summary for screen readers, and keyboard access (focus a chart, then the arrow keys).
- **Landing page** (`/`, P5-09): headline, an example review, how it works, coverage and a closing call to action; it never calls the API. Behind the hero is a smoke shader (`src/components/smoke/`) drawn with React Three Fiber that drifts and swirls toward the cursor. three.js loads only on screens 768 px and wider, with motion allowed and WebGL available (`can-animate.ts`), and only after the first pointer move, key press or scroll; everyone else gets a still image rendered from the same shader (`public/smoke-wide.webp` 15 KB, `public/smoke-tall.webp` 8 KB), which is also what wide screens show until the shader is ready. The rule counts on the page are checked against the backend catalog by a test.
- **Accessibility and polish** (P5-10): every page has its own title ("Reviews · Redline"), which screen readers announce on each in-app navigation. Small buttons grow to 44 px on touch screens. Success toasts close after 5 s; error toasts stay until dismissed. Lighthouse accessibility is 100 on all main pages at desktop and phone size (see `docs/PROGRESS.md`). `npm run build` ends with `scripts/fix-export-segments.mjs`, which renames prefetch files that Next 16.5.1 misnames on Windows (they 404 and log console errors); on Linux it finds nothing to do.
- **Public pages and metadata** (owner add-on after P5-10): `/privacy/` and `/terms/` (written from what the code stores and keeps; update them when storage, retention or sign-in change), a custom 404, a shared footer (Privacy, Terms, Contact via GitHub issues, Source), a sign-in bar on phones that appears while neither landing sign-in button is on screen, a page description and Open Graph preview image (`src/app/opengraph-image.png`, 68 KB, drawn from our own logo), an Apple touch icon, and `robots.txt` and `sitemap.xml` (public pages only; `/app/` and `/auth/` are disallowed and marked noindex). Absolute URLs come from `NEXT_PUBLIC_SITE_URL` at build time (see `.env.example`). No visitor analytics and no cookie banner: the only cookie is the API's 10-minute sign-in cookie, which is strictly necessary.

- **Design tokens** live in `src/app/globals.css` (`--rl-*` variables, from [docs/design-direction.md](docs/design-direction.md)). Components use them through Tailwind classes such as `bg-surface`, `text-brand` and `rounded-card`, so changing one token restyles every place that uses it.
- **Fonts** are self-hosted. Inter and JetBrains Mono come from npm (`@fontsource-variable`). Satoshi is fetched from Fontshare by `scripts/fetch-fonts.mjs` before `dev` and `build`, checked against a pinned SHA-256, and git-ignored: its licence (ITF Free Font License) allows using it on our site but not redistributing the file through a public repository.
- **API client** (P4-07):
  - `openapi.json`: the API's OpenAPI spec, written by `apps/backend/scripts/export_openapi.py`.
  - `src/lib/api/schema.d.ts`: types generated from it with `openapi-typescript`. Never edit it by hand.
  - `src/lib/api/client.ts`: `createApi(baseUrl, token)`, an `openapi-fetch` client typed by those paths.
  - `src/lib/api/contract.ts`: the fields the screens need from each response, checked by the type checker only.

After changing an API route or response model, regenerate both files and type-check (the backend tests and CI fail while the spec is stale):

```bash
cd apps/backend && uv run python scripts/export_openapi.py
cd ../dashboard && npm ci && npm run api:generate && npm run typecheck
```

## License

[Apache License 2.0](LICENSE)
