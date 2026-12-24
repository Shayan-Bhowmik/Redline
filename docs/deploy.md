# Deploy runbook

Where Redline runs and how to deploy it. Secrets and database security are in [security-config.md](security-config.md).

## Backend on Render (P6-04)

Facts from Render's docs, read 2026-12-17 (render.com/docs/free, /pricing, /terms (modified 2026-07-10), /acceptable-use (modified 2025-08-22), /docs/docker, /web-services, /deploys, /monorepo-support, /health-checks, /environment-variables, /deploy-hooks, /build-pipeline):

- **Cost:** Hobby workspace, $0 per month, plus Free compute at $0. Overages are billed only with a payment method on file; without one, Render suspends free services or stops builds for the rest of the month instead. **Never add a payment method.** The docs do not say whether signup asks for a card: if it does, stop.
- **Free instance:** 0.1 CPU, 512 MB RAM, one instance. 750 free instance hours per workspace per month (a service awake all month uses about 744), 5 GB bandwidth per month, 500 build minutes per month.
- **Sleep:** after 15 minutes without inbound HTTP traffic; waking takes "about one minute" (Render) plus our startup. Outbound traffic (the review worker, database queries) does not keep it awake. Missed webhooks are handled in P6-08.
- **Ephemeral:** local files are lost on every restart, deploy and spin-down, and Render may restart a free service at any time. Redline keeps nothing on disk.
- **Not on free:** pre-deploy command (so migrations are run by the owner, see below), shell access, persistent disks, scaling, one-off jobs. Outbound SMTP ports are blocked (Redline sends no mail).
- **Suspension risk:** Render may suspend a free service that starts "an uncommonly high volume" of outbound traffic, naming access to an external database as an example. Redline's traffic is small (pooled connections, one worker thread).
- **Terms:** "own use only"; the free tier is for hobby projects, "not for production applications"; reselling and unauthorized commercial use are banned; users must be 16 or older. Render may suspend or terminate any account without notice. Keep-alive pinging is not addressed: Redline does not ping to stay awake (P6-09 pings once a day for the database only).
- **Region:** cannot be changed later. Must match the Supabase region: Oregon = `us-west-2`, Ohio = `us-east-2`, Virginia = `us-east-1`, Frankfurt = `eu-central-1`, Singapore = `ap-southeast-1`.

Service settings:

| Setting | Value | Why |
|---|---|---|
| Source | Public Git Repository `https://github.com/Shayan-Bhowmik/Redline`, branch `main` | Render gets no access to the GitHub account. Public-repo services deploy only manually or by deploy hook, which is what P7-04's approval gate needs anyway |
| Language | Docker | Builds `apps/backend/Dockerfile` (BuildKit) |
| Root Directory | `apps/backend` | Dockerfile path `./Dockerfile` and build context `.`, both relative to it |
| Instance type | Free | |
| Health check path | `/health` | No database, under 5 s; Render accepts 2xx/3xx within 5 s. A failing instance stops getting traffic after 15 s and is restarted after 60 s |
| Environment | `DATABASE_URL` only for now (the `redline_app` session-pooler URL with `?sslmode=require`, from P6-03) | GitHub settings arrive in P6-05 and P6-07; until then `/webhook` answers 500 (fails closed) and CORS allows no origin |

Render sets `PORT=10000`; the image listens on `$PORT`. Render also sets `WEB_CONCURRENCY` on services created after 2025-12-08, and uvicorn would start that many processes, so the image pins `--workers 1` (one process: the review worker is a thread inside it, and rate limits are kept in memory). Render passes environment variables to Docker builds as build arguments; the Dockerfile declares no `ARG`, so they never enter the image.

Migrations: there is no pre-deploy command on free, so the owner runs `alembic upgrade head` as `postgres` from their machine (P6-03 steps) before deploying code that needs a new migration (still manual after P7-04, see ADR-007).

Production URL: https://redline-api-b9tc.onrender.com (health: `/health`). Warm response: 0.23 s (2026-12-17). Measured cold start: 22.4 s to HTTP 200 after 20+ minutes idle (2026-12-17, one sample).

## Production deploys with approval (P7-04)

Every push to `main` runs CI; after the image is published (P7-03), the `deploy` job in `ci.yml` waits for the owner's approval in the GitHub environment **`prod_env`** (`production` was taken: Vercel's integration already created an unprotected "Production" environment, and names are not case-sensitive), then:
1. calls Render's deploy hook with `ref=<commit>`, so Render builds and deploys exactly that commit from the public repository (200: started; 202: queued behind a running deploy; anything else fails the job);
2. polls `/health` every 15 seconds (up to about 25 minutes, job timeout 30) until its `commit` field equals the approved commit. `/health` reports `RENDER_GIT_COMMIT`, which Render sets to the deployed commit (`unknown` outside Render).

Decision (owner, 2026-12-18): Render builds the commit instead of pulling the GHCR image. Render can deploy public GHCR images without credentials (deploy hook `imgURL=`, which must match the service's image URL), but only on an image-backed service, and Render's docs do not say a Git-backed service can be switched; a new service would change the backend URL in the GitHub App, Vercel, the CSP, CORS and the scheduled workflows. Consequence: the running image is built from the same commit as the scanned GHCR image but is not byte-identical (the runtime stage runs `apt-get upgrade`).

Render facts (render.com/docs/deploy-hooks, /deploys, /health-checks, read 2026-12-18): the hook URL is a secret ("Regenerate hook" if it leaks); `ref` takes a full or short SHA and disables automatic deploys; a deploy whose new instance does not pass health checks within 15 minutes is cancelled and the old version keeps serving. GitHub facts (docs.github.com, "Managing environments for deployment" and "Deployments and environments", read 2026-12-18): on the Free plan required reviewers work for public repositories; an environment secret is available only to jobs that reference the environment and only after approval; "Prevent self-review" would stop the person who pushed from approving, so it stays off (the owner is the only reviewer). The docs state no approval timeout.

Known limit: approving an older waiting run after a newer one was deployed would roll production back to the older commit. Approve the newest run, and reject older ones.

## Dashboard on Vercel (P6-06)

Facts from Vercel's docs, read 2026-12-17 (vercel.com/docs/plans/hobby 2026-11-12, /pricing, /legal/terms 2026-10-19, /docs/limits 2026-12-10, /limits/fair-use-guidelines 2026-12-15, deployment-protection/vercel-authentication 2026-12-15, /project-configuration/git-configuration, /deployments/generated-urls, /deployments/promoting-a-deployment, /environment-variables, /headers/response-headers, /builds/configure-a-build, /monorepos):

- **Cost:** Hobby is free; "you are limited to the usage caps and cannot purchase additional usage". Going over a limit pauses the feature (30 days) or the team; Vercel "may terminate your account" for exceeding limits. Card details appear only when upgrading to Pro. **Never add a payment method or upgrade.**
- **Terms:** Hobby is for "personal or non-commercial use" only; Vercel may disable a Hobby deployment without notice. Hobby content may be used to train Vercel's AI models (Terms section 3; the repository is public anyway). A Hobby project cannot connect to a repository owned by a GitHub organization (this one is owned by a personal account).
- **Limits that matter:** 100 GB data transfer and 1M CDN requests per month, 100 deployments per day, one build at a time, 45-minute builds.
- **Previews:** new projects start with Vercel Authentication (Standard Protection): preview deployments need a Vercel login. Preview and generated URLs get `X-Robots-Tag: noindex`.

Project settings:

| Setting | Value | Why |
|---|---|---|
| Git repository | `Shayan-Bhowmik/Redline` (Vercel's GitHub app on this repository only) | Preview deployment for every pushed branch |
| Root Directory | `apps/dashboard` | `vercel.json` and `package.json` are there |
| Framework preset | Next.js | Vercel runs `npm run build`, so `prebuild` (fetches the Satoshi font, hash-pinned) and `postbuild` run |
| Environment variables (Production and Preview) | `NEXT_PUBLIC_API_URL=https://redline-api-b9tc.onrender.com`; `NEXT_PUBLIC_SITE_URL=https://redline-dashboard-alpha.vercel.app`, both of type Config, not Secret (they are public; a saved Secret cannot be changed to Config, only deleted and re-added) | Inlined at build time; a change needs a new deployment |
| `git.deploymentEnabled` in `vercel.json` | `{"main": false}` | Pushes to `main` build nothing, so production changes only by the owner's action (the approval-gated workflow, P7-05). Every other branch still gets a preview |
| Headers | `vercel.json` | See security-config.md "Dashboard security headers" |

Promote to Production rebuilds the deployment with the Production environment variables. The CORS allowlist on Render must list the production URL (`CORS_ALLOWED_ORIGINS`), and `CORS_PREVIEW_VERCEL_PROJECT` / `CORS_PREVIEW_VERCEL_SCOPE` let previews of this project call the API (see "Pull request previews (P7-09)").

Production (2026-12-17): project `redline-dashboard`, production URL https://redline-dashboard-alpha.vercel.app (the plain name was taken), scope slug `shayan-bhowmiks-projects`. The import made the first production deployment even with `"main": false`. On Render, settings go under **Environment Variables**, not **Secret Files**: Secret Files become files under `/etc/secrets/` and the app does not read them.

Checked 2026-12-17: production serves the `vercel.json` headers and Vercel's HSTS; previews redirect to Vercel login; the API answers CORS for the production origin and a per-commit preview origin, and not for a branch URL or another site; `/auth/github/login` redirects to GitHub with PKCE; an unsigned webhook gets 401.

## Rollback (P7-07)

**Actions → Rollback backend → Run workflow** puts an earlier commit of `main` back on Render. Production is built from commits (P7-04), so a rollback names a commit, not a GHCR image; the image of every commit stays in GHCR for reference.

1. Pick the commit: **Actions → CI**, filter by branch `main`, open the last run whose deploy was good, and copy the full SHA (40 characters) from its commit link. Or: `git log --first-parent --format="%H %cs %s" origin/main`.
2. **Actions → Rollback backend → Run workflow**, branch `main`, paste the SHA, **Run workflow**.
3. The **Check the commit** job runs first, without approval. It fails for a SHA that is not on `main`, is older than P7-04 (its `/health` has no `commit`, so the rollback could not be confirmed), or whose GHCR image has no valid signature from `ci.yml` on `main` (P7-10: commits before P7-10 are unsigned, so rollbacks reach only P7-10 and later). Its summary names the commit, and a warning lists migrations added after it.
4. Read that, then **Review deployments → prod_env → Approve and deploy**.
5. The job asks Render to build that commit and waits until `/health` reports it (`.github/scripts/render_deploy.sh`, shared with the CI deploy). Expected: `Render is serving <SHA>` in the job summary, and https://redline-api-b9tc.onrender.com/health shows `"commit":"<SHA>"`. If the old commit fails Render's health check, Render keeps the current version and the job fails after about 25 minutes.
6. Roll forward later by merging a fix (normal approved deploy) or by running this workflow with the newest `main` SHA.

**Database:** migrations are applied by hand and never undone, so tables and columns added after the chosen commit stay. Older code ignores extra tables, and Redline's migrations so far only add things, so that is usually safe. A rollback across a migration that renames or removes something needs a down-migration first; do not approve until that is decided.

**Dashboard:** this workflow rolls back the backend only. The dashboard stays on its last approved deploy; to change it, merge a revert (it deploys after approval).

Rollback and the CI deploy share the concurrency group `deploy-production`, so they never run at the same time.

## Dashboard production deploys (P7-05)

After the backend deploy of the same commit succeeds, the `deploy-dashboard` job in `ci.yml` waits for a second approval in **`prod_env`**, then runs Vercel's documented external-pipeline flow with the CLI pinned to `vercel@69.5.0`: `vercel pull --environment=production`, `vercel build --prod` (the static export, built in CI), `vercel deploy --prebuilt --prod` (uploads the built output; Vercel does not rebuild it). It then fetches the production URL until the page's `<meta name="redline-commit">` equals the approved commit. Every page carries that tag (`GITHUB_SHA` in CI, `VERCEL_GIT_COMMIT_SHA` on Vercel preview builds, `dev` locally).

- **Secrets and settings** (environment `prod_env`): secret `VERCEL_TOKEN`, a **project-scoped** Vercel token (Vercel: such a token "denies any request to another project"); variables `VERCEL_ORG_ID` and `VERCEL_PROJECT_ID` (from `.vercel/project.json` after `vercel link`, not secret). The token goes only to the pull and deploy steps, not to the build, which runs the repository's npm scripts.
- `vercel.json` keeps `git.deploymentEnabled {"main": false}`, which Vercel's guide asks for so a Git deployment does not race the pipeline; branch previews still build.
- Two approvals per merge: the backend deploy, then the dashboard deploy (it only becomes ready after the backend is live). Reject both for a merge you do not want live.

Vercel docs read 2026-12-18: docs/git/external-pipelines (2026-12-16), /docs/cli/deploy, /cli/build, /cli/pull, /cli/global-options (2026-11), /docs/monorepos (2026-12-16; "Vercel CLI should not be invoked from the subdirectory"), /docs/accounts/access-tokens (2026-12-14). Not stated in the docs: whether `vercel build` honours the dashboard's Root Directory when run from the repository root (the monorepo page implies it), and whether it needs the token (the job assumes not).

## Cold starts (P6-08)

A webhook that arrives while the service sleeps wakes it, but GitHub gives up after 10 seconds and does not retry. The backend asks GitHub to redeliver such deliveries itself: about 30 seconds after startup, then every 5 minutes while awake (details in security-config.md, "Webhook verification"). Expected: a pull request opened while the service sleeps gets its review within about 2 minutes (wake-up, then the first redelivery pass). In the app's **Advanced → Recent Deliveries** this shows as a failed delivery followed by a successful redelivery with the same GUID; Render's log shows `asked GitHub to redeliver delivery id=...`. If Render instead holds the request and passes it on after waking, the original is processed and nothing is redelivered.

The dashboard shows "waking the server" when an API call takes more than 2.5 seconds, and keeps retrying for up to 90 seconds.

## Keep-alive and uptime check (P6-09)

Facts read 2026-12-17:
- **Supabase** (docs/guides/platform/free-project-pausing, /pricing): a Free project is paused after 7 days without "sufficient user database activity"; "a few user requests to the database each day" is typically enough. The docs do not say whether pooler connections count. The owner gets a warning email about a week before, and a paused project can be resumed from the dashboard for up to 1 year, with its data.
- **GitHub Actions** (actions/.../disabling-and-enabling-a-workflow, usage-limits-billing-and-administration, workflow-syntax on.schedule): standard runners are free for public repositories; scheduled runs use the default branch, can be delayed or dropped under load (busiest at the top of the hour), and "in a public repository, scheduled workflows are automatically disabled when no repository activity has occurred in 60 days". A scheduled run is not repository activity.

Workflows:
- `.github/workflows/keepalive.yml`, daily at 05:41 UTC: `GET /health/db` (runs `SELECT 1`), retried every 15 s for up to 5 minutes for the cold start. The request also wakes the backend, whose worker polls the job table every 2 seconds for the ~15 minutes it stays awake, so the database sees real queries every day.
- `.github/workflows/uptime.yml`, hourly at :17: the dashboard and `/health` must answer 2xx, retried every 15 s for up to 5 minutes (raised 2026-12-24: a waking Render service can answer 502 at once, and 4 quick tries reported outages that were not real). Down: opens one issue titled "Uptime: Redline is down" (never a second while one is open) and the run fails. Up: closes that issue with a comment. Run it by hand with **simulate_outage** ticked to test: it also checks a path that always answers 404.
- Render cost: each hourly check wakes the backend for about 15 minutes, roughly 190 instance hours a month of the free 750.

**If the workflows stop:** after 60 days with no commits, GitHub disables both. Repository → **Actions** → pick the workflow in the left list → **Enable workflow** (or `gh workflow enable keepalive.yml` and `gh workflow enable uptime.yml`). If Supabase paused meanwhile: Supabase dashboard → the project → **Resume project**.

## Settings backup (P6-10)

Supabase Free has no automatic backups. The only data a person types in is each repository's on/off switch and settings (dashboard → Repositories → Settings); reviews come back with the next pull request. `apps/backend/scripts/settings_backup.py` exports them to JSON and restores them.

Run from `apps/backend` with the production `DATABASE_URL` (the `redline_app` connection string from your password manager) in a `.env` file outside the repository, for example `C:\Users\Admin\Documents\redline-prod.env`:

```
uv run --env-file C:\Users\Admin\Documents\redline-prod.env python scripts/settings_backup.py export C:\Users\Admin\Documents\settings-backup.json
uv run --env-file C:\Users\Admin\Documents\redline-prod.env python scripts/settings_backup.py import C:\Users\Admin\Documents\settings-backup.json
```

- Export: `exported N repositories to ...`. The file has repository names, IDs, switches and settings, no secrets; still keep it outside the repository (`settings-backup*.json` is git-ignored).
- Import checks every entry first (the same check as the dashboard) and changes nothing if one is invalid. It restores repositories by GitHub repository ID; ones not in the database yet are listed as skipped: sign in to the dashboard once (that syncs them) and import again.
- When: after changing settings in the dashboard, and before anything risky to the database.

## Pull request previews (P7-09)

Vercel's GitHub app builds a preview for every pushed branch except `main` and comments on the pull request with a **Preview** link (the branch URL, `redline-dashboard-git-<branch>-shayan-bhowmiks-projects.vercel.app`). Each preview is also on a per-commit URL (`redline-dashboard-<9 characters>-shayan-bhowmiks-projects.vercel.app`, Vercel's "Visit" button on the deployment).

- **Protected:** Vercel Authentication (Standard Protection) stays on. Opening a preview without a Vercel login redirects to `vercel.com/sso-api` (checked 2026-12-19 on PR #73's preview).
- **API calls (CORS):** both the branch URL and per-commit URLs of this project in this scope may call the API. Another Vercel account whose scope ends in `-shayan-bhowmiks-projects` could make a matching branch URL (owner decision 2026-12-19, accepted): the API takes only bearer tokens, never cookies, across sites, so such a page gets nothing a visitor has not signed in to there.
- **Sign-in:** the login page sends its origin (`/auth/github/login?return_to=…`). The API sends the browser back to it only when it is a per-commit URL of this project (the random part cannot be chosen by anyone else); otherwise, the branch URL included, to `DASHBOARD_URL` (production). Kept in a short-lived cookie on the API, checked again at the callback. To sign in on a preview: open the deployment's per-commit URL, then sign in.
- Previews use the Preview environment variables, which point at the production API (`NEXT_PUBLIC_API_URL`), so a preview shows production data to whoever signs in.

