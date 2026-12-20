# Security configuration

What Redline is allowed to do, and where every secret lives. Completed in P8-03 (2026-12-19): every setting the code reads, every secret in workflows and every workflow permission is listed here (inventory taken with `grep` over `apps/` and `.github/workflows/`). Never put a secret value in this file, only its name and location. Which threat each control answers: [threat-model.md](threat-model.md).

## GitHub Apps

Two separate apps, so development never touches production data or credentials.

| | Development | Production |
|---|---|---|
| Name | Redline Gate Dev (slug `redline-gate-dev`, bot `redline-gate-dev[bot]`) | Redline Gate (registered 2026-12-17, P6-06/P6-07) |
| Installable on | Only this account (private) | Only this account (private) |
| Installed on | `redline-sandbox` repository only | `redline-sandbox` (P6-07); `Redline` added in P7-08 |
| Webhook URL | A smee.io channel forwarding to `127.0.0.1:8000/webhook` (see [local-webhooks.md](local-webhooks.md)); the channel URL is kept private | `https://redline-api-b9tc.onrender.com/webhook`; sign-in callback `https://redline-api-b9tc.onrender.com/auth/github/callback` |

### Permissions (least privilege)

| Scope | Permission | Access | Why |
|---|---|---|---|
| Repository | Contents | Read-only | Read changed files when a patch is missing or truncated |
| Repository | Metadata | Read-only | Mandatory for every GitHub App; repository names and IDs |
| Repository | Pull requests | Read and write | Read the changed files and diff; post the review with inline comments |
| Everything else | - | No access | Not needed |

Checked against both apps' settings pages by the owner on 2026-12-19: these permissions and the Pull request event only.

No organization or account permissions. "Request user authorization (OAuth) during installation" and Device Flow are off. Dashboard sign-in uses each app's own client ID and client secret (ADR-004), so there is no separate OAuth app.

### Events

| Event | Why |
|---|---|
| Pull request | Triggers a review on `opened`, `synchronize` and `reopened` (filtered in P1-06) |

## Webhook verification

- Every `POST /webhook` is checked before anything else reads the body: `X-Hub-Signature-256` must equal `sha256=` + hex HMAC-SHA256 of the **raw** body keyed with `GITHUB_WEBHOOK_SECRET` (`redline/signature.py`).
- Comparison uses `hmac.compare_digest` on bytes (constant time; non-ASCII headers cannot raise).
- Missing, malformed, forged or tampered: 401, logged with the delivery ID only (never the signature or secret).
- Secret not configured: 500 for every delivery (fail closed); GitHub shows it as a failed delivery to redeliver later.
- Replay protection: after the signature passes, `X-GitHub-Delivery` is stored in `deliveries` (primary key). A repeat gets 200 and is not processed again. Recording happens only after verification, so unsigned requests cannot pre-claim delivery IDs. A missing or over-64-character ID gets 400. Rows older than 7 days are deleted at startup.
- Missed deliveries (P6-08, `redline/redeliver.py`): GitHub gives a delivery 10 seconds and never retries, and the sleeping Render service takes longer to wake. 30 seconds after startup and then every 5 minutes, the service lists the app's deliveries from the last 24 hours (`GET /app/hook/deliveries`, authenticated with the app's JWT, never an installation token) and asks GitHub to redeliver (`POST /app/hook/deliveries/{id}/attempts`) each GUID that has no `OK` attempt, is not in `deliveries` (so the service never received it), and has had fewer than 3 attempts. A redelivery keeps its `X-GitHub-Delivery` GUID, so it goes through the same signature and replay checks; it cannot cause a second review. GitHub's docs (read 2026-12-17): redelivery is possible for 3 days; no redelivery rate limit is stated.
- Event filter and loop guard (`redline/events.py`): only `pull_request` with action `opened`, `synchronize` or `reopened` is accepted (202). Drafts are skipped. Events whose `sender.login` is the app's own bot (`<GITHUB_APP_SLUG>[bot]`, compared case-insensitively) are ignored, so Redline never reacts to its own activity. Everything else gets 200 and nothing happens. A missing `GITHUB_APP_SLUG` fails closed with 500.
- The body is never parsed in the webhook handler before verification passes: JSON is parsed only after the signature passes (unsigned malformed JSON gets 401, signed malformed JSON gets 400).

## GitHub App authentication

- `redline/github_app.py` signs a JWT with the app private key (RS256; `iat` 60 s in the past, `exp` 9 minutes later, `iss` = Client ID) and exchanges it at `POST /app/installations/{id}/access_tokens` for an installation token (valid 1 hour).
- Installation tokens are cached in memory per installation and refreshed 5 minutes before `expires_at`, under a lock so concurrent workers refresh once. Nothing is written to disk or the database.
- Neither the JWT nor tokens are logged; a test checks the log output at DEBUG level. Failed calls raise `httpx.HTTPStatusError`, whose message has the URL and status only.
- API calls send `Accept: application/vnd.github+json` and `X-GitHub-Api-Version: 2026-03-10` (latest per GitHub's API versions page, read 2026-12-14).

## Settings and secrets (P6-05)

Every setting the API reads. Production values live only in the Render service's environment variables (Settings, Environment); development values in the owner's untracked root `.env` (copied from `.env.example`). Secret values are never written to the repository, logs, test fixtures or docs: this file names them and says where they live.

| Setting | Secret | Required | Purpose | Development | Production |
|---|---|---|---|---|---|
| `DATABASE_URL` | Yes (holds the `redline_app` password) | Yes | Database connection: session pooler, role `redline_app`, `?sslmode=require` (P6-03) | `sqlite:///./redline.db` in `.env` | Render variable; also in the owner's password manager |
| `GITHUB_WEBHOOK_SECRET` | Yes | Yes | Verifies `X-Hub-Signature-256` on webhooks (P1-03) | `.env` | Render variable; also in the GitHub App's webhook settings |
| `GITHUB_APP_PRIVATE_KEY_BASE64` | Yes | Yes | The App's private key (`.pem`), base64-encoded on one line; signs the app JWT (RS256) for installation tokens (P1-07) | `.env`; the `.pem` file kept outside the repository | Render variable |
| `GITHUB_APP_CLIENT_SECRET` | Yes | Yes | Exchanges the dashboard sign-in code with GitHub (P4-03, ADR-004) | `.env` | Render variable |
| `AUTH_TOKEN_SECRET` | Yes | Yes | Signs the 1-hour dashboard tokens (HS256); 32+ random characters | `.env` | Render variable |
| `GITHUB_APP_CLIENT_ID` | No | Yes | The App's **Client ID** (starts with `Iv`), not the numeric App ID: the JWT accepts either, but GitHub's sign-in page answers 404 to the App ID. JWT `iss` and sign-in client ID | `.env` | Render variable |
| `GITHUB_APP_SLUG` | No | Yes | The App's URL name; its bot `<slug>[bot]` is ignored so Redline never reacts to itself | `.env` (`redline-gate-dev`) | Render variable (P6-07) |
| `API_PUBLIC_URL` | No | Yes | Where GitHub sends users back after sign-in (this API) | `.env` | Render variable: the onrender.com URL |
| `DASHBOARD_URL` | No | Yes | Where the API sends users after sign-in; fixed by configuration, so the callback cannot be an open redirect | `.env` | Render variable: the Vercel URL (P6-06) |
| `CORS_ALLOWED_ORIGINS` | No | Yes | Dashboard origins allowed to call the API from a browser (P4-08) | `.env` | Render variable (P6-06) |
| `CORS_PREVIEW_VERCEL_PROJECT`, `CORS_PREVIEW_VERCEL_SCOPE` | No | No (both or neither) | Also allow the dashboard's Vercel preview deployments: per-commit and branch URLs may call the API, sign-in returns only to per-commit URLs (P6-06, P7-09) | unset | Render variables: the Vercel project name and the account's scope slug |
| `REVIEW_RETENTION_DAYS` | No | No (90) | Days to keep reviews (FR-33) | `.env` | Render variable if changed |
| `PORT`, `WEB_CONCURRENCY` | No | Set by Render | Listening port; ignored worker count (the image pins one process) | - | Render |
| `RENDER_GIT_COMMIT` | No | Set by Render | The deployed commit, reported by `/health` (P7-04); `unknown` elsewhere | unset | Render, automatically |
| `TEST_POSTGRES_URL` | No (throwaway test password) | Tests only | Runs the Postgres-only tests (`test_db_security.py` and others); skipped when unset | unset, or a local Docker Postgres | CI: the job's own service container (`redline-test`, deleted with the job) |

Dashboard build settings (Vercel project, Production and Preview; inlined into the static files at build time, so nothing secret may go here):

| Setting | Purpose | Value |
|---|---|---|
| `NEXT_PUBLIC_API_URL` | The API the dashboard calls | `https://redline-api-b9tc.onrender.com` (type Config) |
| `NEXT_PUBLIC_SITE_URL` | Canonical URL for metadata, sitemap and robots | `https://redline-dashboard-alpha.vercel.app` (type Config) |
| `GITHUB_SHA`, `VERCEL_GIT_COMMIT_SHA` | The commit in `<meta name="redline-commit">` (P7-05) | Set by GitHub Actions or Vercel; `dev` locally |

Secrets that are not API settings:

| Secret | Purpose | Where |
|---|---|---|
| Supabase `postgres` password | Database owner: migrations and role changes only (P6-03) | Owner's password manager; a git-ignored `.env.supabase` only while migrating |
| `POSTGRES_PASSWORD` | The local Docker Compose Postgres (P6-02) | Owner's `.env` only |
| smee.io channel URL | Forwards development webhooks to the laptop; anyone with it can read them | Development GitHub App settings and the owner's notes only |
| Render deploy hook URL | Triggers a deploy (P7-04) | GitHub environment secret `RENDER_DEPLOY_HOOK` in environment `prod_env` (required reviewer: owner; branch `main` only), read only by the `deploy` job after approval |
| Vercel token (`VERCEL_TOKEN`) | Deploys the dashboard to production (P7-05) | GitHub environment secret in `prod_env`; project-scoped to `redline-dashboard`; given only to the pull and deploy steps after approval. `VERCEL_ORG_ID` / `VERCEL_PROJECT_ID` are environment variables (identifiers, not secrets) |
| GitHub fine-grained token for Terraform | Applies `infra/github/main.tf` (P7-12): Administration and Environments read and write, this repository only, 7-day expiry | Created by the owner when needed, typed into one PowerShell window (`GITHUB_TOKEN`), never saved to a file; deleted after use |
| `GITHUB_TOKEN` in workflows | Each job's automatic token, valid only during the run | GitHub Actions; its permissions per job are listed below |
| Sigstore signing certificate | Keyless image signing (P7-10) | Nothing stored: issued per run from GitHub's OIDC token, valid about 10 minutes |
| GitHub App private keys (`.pem`) | Downloaded from the app's settings when created or rotated | Base64 copy in Render only; the file is deleted or kept offline, never in the repository (`*.pem` is git-ignored) |

### Workflow permissions

Every workflow starts from `contents: read` or nothing; jobs get more only where noted. Third-party actions are pinned to full commit SHAs, and every checkout sets `persist-credentials: false`.

| Workflow | Job | `GITHUB_TOKEN` permissions | Secrets and variables |
|---|---|---|---|
| `ci.yml` | backend, api-client, dashboard, image | `contents: read` | none |
| `ci.yml` | publish (pushes to `main` only) | `contents: read`, `packages: write`, `id-token: write` | none (logs in to GHCR with `GITHUB_TOKEN`) |
| `ci.yml` | deploy (`prod_env`, owner approval) | `contents: read` | `RENDER_DEPLOY_HOOK` |
| `ci.yml` | deploy-dashboard (`prod_env`, owner approval) | `contents: read` | `VERCEL_TOKEN`, `VERCEL_ORG_ID`, `VERCEL_PROJECT_ID` |
| `security.yml` | CodeQL, Secrets (gitleaks) | `contents: read`, `security-events: write` (upload to the Security tab) | none |
| `security.yml` | Dependencies | `contents: read` | none |
| `rollback.yml` | Check the commit | `contents: read` | none |
| `rollback.yml` | Roll back backend on Render (`prod_env`, owner approval) | `contents: read` | `RENDER_DEPLOY_HOOK` |
| `uptime.yml` | check | `contents: read`, `issues: write` | none |
| `keepalive.yml` | ping | none (`permissions: {}`) | none |

### Repository and hosting settings

| Setting | Where | State |
|---|---|---|
| `main` ruleset: pull request required, 9 required checks, no force push or deletion | GitHub, managed in `infra/github/main.tf` (P7-12) | On |
| `prod_env`: owner as required reviewer, `main` only | GitHub, managed in `infra/github/main.tf` | On |
| Secret scanning alerts and push protection | GitHub, repository Settings, Advanced Security | On. Before 2026-12-20 only the owner's personal push protection was active (it blocked AWS example keys in P2-11); repository-level alerts were turned on with the security policy |
| Private vulnerability reporting | GitHub, repository Settings, Advanced Security | On; how to report is in [SECURITY.md](../SECURITY.md) |
| Dependabot alerts | GitHub, repository Settings, Code security | On (owner confirmed 2026-12-19) |
| Vercel Authentication (Standard Protection) on previews | Vercel project, Deployment Protection | On (checked 2026-12-19) |
| Two-factor authentication | GitHub, Render, Supabase and Vercel accounts | On (owner confirmed 2026-12-19) |
| Payment methods | Render, Supabase, Vercel | None on file, never add one (ADR-002) |

**Startup check** (`redline/settings.py`, run first in the server's startup): the server refuses to start while any required setting is missing or malformed. It checks that the database URL is Postgres or SQLite, that the Client ID is not the numeric App ID, that the private key decodes to a PEM private key, that `AUTH_TOKEN_SECRET` has 32+ characters, that the two URLs are http(s), and that the retention is a whole number of at least 1. It lists every problem in one line by setting name, never by value, and uvicorn exits with code 3 ("Application startup failed"). On Render a new deploy that fails this way never gets traffic (health checks gate it), so the previous deploy keeps serving. Tests: `tests/test_settings.py`, including a real server process started with a missing secret, a log check over startup and a signed webhook at DEBUG level, and a check that every required setting is in `.env.example` and in this file. The request-time checks stay as a second line (for example the webhook still answers 500 without its secret).

### Rotation

General order: create the new value, put it in Render (Environment, edit, "Save and deploy"), confirm `/health` and the feature work, then revoke the old value. Write the new value to the password manager first.

- **`GITHUB_WEBHOOK_SECRET`:** generate 32 random bytes as hex; set it in the GitHub App's settings (Webhook secret) and in Render at the same time. Deliveries in between fail with 401; redeliver them from the App's Advanced tab (P6-08 does this automatically).
- **GitHub App private key:** generate a new key in the App's settings, base64 it on one line, set `GITHUB_APP_PRIVATE_KEY_BASE64`, deploy, confirm a review works, then delete the old key in the App's settings. Both keys work meanwhile (up to 25), so there is no downtime. Private keys never expire; GitHub keeps only the public half.
- **`GITHUB_APP_CLIENT_SECRET`:** generate a new client secret in the App's settings, set it, deploy, confirm sign-in works, then delete the old one. Both work meanwhile.
- **`AUTH_TOKEN_SECRET`:** set new 32+ random characters and deploy. Everyone signed in must sign in again (tokens last 1 hour anyway).
- **`redline_app` password (inside `DATABASE_URL`):** in Supabase's SQL Editor run `ALTER ROLE redline_app WITH PASSWORD '<new>';` (do not save the query), update `DATABASE_URL` in Render and deploy, then run `scripts/check_db_security.py` with the new URL. Requests fail between the two steps, so do it while idle. If the pooler reports a circuit breaker or "Tenant or user not found", wait a minute and retry.
- **Supabase `postgres` password:** reset it in the project's database settings. Only migrations use it; nothing to deploy.
- **If a secret leaks:** rotate it as above at once, then check the logs (Render, GitHub App deliveries, Supabase) for use since the leak.

Rules:

- `.env`, `.env.*` (except `.env.example`), `*.pem` and `*.key` are git-ignored. Only `.env.example` with placeholders is committed.
- The webhook secret is random with high entropy (32 random bytes, hex), generated on the owner's machine.
- Secrets never appear in logs, test fixtures or docs.

## Database (Supabase, P6-03)

Decisions, from Supabase's and Render's docs read on 2026-12-16 (sources listed at the end of this section).

- **Plan:** Free. It costs nothing and is never charged (Supabase: "you will not be charged while using the Free Plan"); going over a quota restricts the project instead of billing it. Never add a payment method. Free has no automatic backups and no point-in-time recovery, and pauses after 7 days with little database activity (P6-09 handles keep-alive; backups are P8).
- **Region:** must match the Render region, and neither can be changed later. Render Oregon = Supabase `us-west-2`, Ohio = `us-east-2`, Virginia = `us-east-1`, Frankfurt = `eu-central-1`, Singapore = `ap-southeast-1`.
- **Connection: the shared pooler (Supavisor) in session mode, port 5432.** The direct connection is IPv6-only on Free (IPv4 is a paid add-on, Pro plan only), and Render's docs say nothing about outbound IPv6; the pooler is IPv4 on every plan. Session mode suits a long-running server and supports prepared statements (transaction mode, port 6543, does not, and is meant for serverless). Host from the project's Connect dialog (`aws-<n>-<region>.pooler.supabase.com`; the number cannot be guessed); username `<role>.<project-ref>`.
- **Pool settings (`redline/db.py`):** session mode gives each client its own server connection, and the Free compute allows 15 per role by default (60 in total). The engine keeps at most 10 (`pool_size=5`, `max_overflow=5`) and pings before use (`pool_pre_ping`), so connections the pooler dropped while Render slept are replaced instead of failing a request. Migrations use no pool.
- **TLS:** `?sslmode=require` on every Supabase URL, and "Enforce SSL on incoming connections" on in the project's database settings. `verify-full` with Supabase's CA certificate would also check the server's identity; not done, since it needs the certificate shipped with the image. Accepted risk (threat model, P8-02/P8-03): to add it later, download the CA from the project's database settings, copy it into the image and add `sslrootcert=<path>&sslmode=verify-full` to `DATABASE_URL`.
- **Roles:** migrations run as `postgres` (owns the tables; table owners are not subject to RLS). The API connects as **`redline_app`**, created by migration `9de7d7204723` without a password (the owner sets it in Supabase, so no secret is in the repository). It may only `SELECT`, `INSERT`, `UPDATE` and `DELETE` rows and use sequences: no superuser, no BYPASSRLS, no CREATE on the schema, no TRUNCATE, no access to `alembic_version`.
- **Row-level security:** on for every table in `public`, including `alembic_version`. Each app table has one policy, `redline_app_all`, `FOR ALL TO redline_app USING (true)`; no other role has a policy, so every other role sees no rows. Tenant isolation stays in the API's queries (above); RLS is the wall around the database, not the per-user filter.
- **Data API locked out three ways:** (1) turned off in the dashboard (Integrations, Data API, "Enable Data API" off: then no REST endpoint answers, whatever the grants); (2) the migration revokes every table, sequence and function privilege in `public` from `anon`, `authenticated` and `service_role`, and revokes Supabase's default grants on future objects (`service_role` bypasses RLS, so the revoked grants are what stop it); (3) RLS with no policy for those roles. Functions: Postgres lets every role (`PUBLIC`) execute a new function by default, so migration `6f10557f4601` revokes `EXECUTE` on all functions in `public` from `PUBLIC` and removes that default for functions the migrating role creates later. This covers Supabase's own `SECURITY DEFINER` helper `public.rls_auto_enable()`, the event trigger that turns on RLS for new tables (it still works after the revoke: event triggers do not check the caller's `EXECUTE`, verified locally).
- **Keys:** the anon (publishable) and service_role (secret) API keys are not used anywhere: not in the backend, the dashboard, CI or any config. The API talks to Postgres only.
- **Later tables:** a new table needs the same grant, RLS and policy in its migration. `tests/test_db_security.py` and `scripts/check_db_security.py` fail until it has them.

Checks:

- `apps/backend/tests/test_db_security.py` (Postgres in CI): recreates Supabase's Data API roles and default grants, shows `anon` can read a table before the migration, then that `anon`, `authenticated` and `service_role` can neither read nor delete in any table after it; that `redline_app` reads and writes rows but cannot create, truncate or alter; and that the check script passes and catches a table with RLS turned off.
- `apps/backend/scripts/check_db_security.py`: the owner runs it against Supabase. As `postgres` it checks the catalog (RLS, policies, every role's table privileges, and that only the owner can execute functions in `public`); as `redline_app` it reads every table and confirms it cannot create, truncate or read `alembic_version`. It changes nothing and prints only table and role names.

Security Advisor after migration `9de7d7204723` (owner, 2026-12-16): 0 errors; 2 warnings, "Public / Signed-In Users Can Execute SECURITY DEFINER Function" on `public.rls_auto_enable()` (fixed by `6f10557f4601`); 1 info, "RLS Enabled No Policy" on `alembic_version` (intended: only the owner reads it).

Sources: supabase.com/docs/guides/database/connecting-to-postgres, /platform/compute-and-disk, /platform/ipv4-address, /platform/ssl-enforcement, /api/securing-your-api, /database/postgres/row-level-security, /database/postgres/roles, /platform/free-project-pausing, /platform/backups, /platform/regions, /platform/billing-faq, /platform/cost-control; render.com/docs/regions, /free, /outbound-ip-addresses.

## Tenant isolation (P4-04)

At every sign-in the API asks GitHub, with the user's token, which installations of the app the user can access (`GET /user/installations`) and which repositories in each (`GET /user/installations/{id}/repositories`), and replaces that user's `user_installations` and `user_repositories` rows, so lost access disappears at the next sign-in. Every dashboard query joins through those rows: another user's repository answers 404. Changing settings needs GitHub `admin` permission on the repository (owner decision 2026-12-15), otherwise 403.

## API protections (P4-08)

- **CORS allowlist:** browsers may call the API only from the origins in `CORS_ALLOWED_ORIGINS` (exact scheme, host and port, comma-separated, read at startup). Unset allows none and `*` is ignored. Methods GET, POST and PUT; headers `Authorization` and `Content-Type`; no credentials (the API takes a bearer token, never cookies, across origins). A preflight from any other origin gets 400 and no `Access-Control-Allow-Origin`. Production sets it to the Vercel production URL (P6-06). Preview deployments are allowed by pattern when `CORS_PREVIEW_VERCEL_PROJECT` and `CORS_PREVIEW_VERCEL_SCOPE` are set: `https://<project>-<9 letters/digits>-<scope>.vercel.app` (per-commit) and, since P7-09, `https://<project>-git-<branch>-<scope>.vercel.app` (branch, the link Vercel posts on pull requests). Another account whose scope ends in `-<scope>` could produce a matching branch URL (accepted: no cookies cross sites, so it gains nothing); the random 9-character part cannot be chosen, so sign-in returns only to per-commit URLs (`auth.py`, `return_to`), else to `DASHBOARD_URL`. Tests in `test_api_security.py` and `test_auth.py`.
- **Rate limit:** 120 requests per signed-in user per minute (sliding window), then 429 with `Retry-After`. Counted after the token is checked, in the process's memory: right for one Render instance. Reruns also count toward the 20 reviews per repository per day.
- **Input validation:** path IDs must be 1 to 2^31-1 (422 otherwise, never an SQL overflow); the settings body is strict (`enabled` must be a JSON boolean), at most 64 KB, and checked by the same rules as `.redline.yml`; query values are bounded (`limit` 1 to 100, `status` and `range` from fixed lists); cursors that do not decode give 400.
- **Tests:** `apps/backend/tests/test_api_security.py`. It fails when a route is added without being listed as public by design or probed for cross-tenant access.

## Image checks in CI (P7-02)

The `image` job in `ci.yml` runs on every pull request:
- **hadolint** v2.16.1 lints `apps/backend/Dockerfile`; any finding fails the job.
- **Build** of the production image, saved as a tar (no registry, no push).
- **Syft** v1.58.0 writes a CycloneDX SBOM, attached to the run as the artifact `sbom-<commit>` (kept 90 days), even when the scan fails.
- **Grype** v0.124.0 scans the SBOM and **fails on any High or Critical vulnerability that has a fix** (`--only-fixed --fail-on high`). Without `--only-fixed` every build would fail: on 2026-12-18 the Debian base had 61 High or Critical with no Debian fix ("won't fix" or not yet fixed), none in Python packages. They stay visible in the log.
- The tools run from their vendors' Docker images pinned by digest, so no third-party action code runs; `upload-artifact` is pinned to its commit SHA.

The runtime stage runs `apt-get upgrade` so Debian security fixes newer than the pinned base image are included (on 2026-12-18: OpenSSL 3.5.10, glibc deb13u6, passwd 4.17.5, all fixed after the base was built). Shortcut: the package set then depends on the build day; drop it when the base image digest is bumped to one that already has the fixes. Image size went from 302 MB to 343 MB.

Checked locally: the current image passes; a copy with `jinja2==2.10` added (GHSA-462w-v97r-4m45, High, fixed in 2.10.1) fails the scan with exit code 2. `USER` is numeric (`10001:10001`, hadolint DL3066).

## Security scans (P7-06)

`.github/workflows/security.yml` runs on every pull request, every push to `main`, and Mondays 04:23 UTC (new advisories against unchanged code). Three jobs, each failing on High:

| Job | Tool (pinned) | Scope | Fails on | Results |
|---|---|---|---|---|
| CodeQL (actions / javascript-typescript / python) | `github/codeql-action` v4.39.7 (SHA) | all code except `apps/backend/eval/corpus` and `sandbox` (deliberately insecure samples) and `apps/backend/tests` (never shipped; the PKCE test's SHA-256 was reported as weak password hashing), see `.github/codeql/codeql-config.yml`. On pull requests CodeQL reports only findings in changed lines; pushes to `main` and the weekly run check everything | any unsuppressed result with `security-severity` 7.0 or more | Security tab → Code scanning |
| Secrets (gitleaks) | `zricethezav/gitleaks` v8.30.1 (digest) | the whole history of the checked-out commit (`--log-opts=HEAD`; other branches are skipped, so a leftover demo branch cannot fail unrelated PRs); values redacted in the report | any finding | Security tab → Code scanning (category `gitleaks`) |
| Dependencies | `pip-audit` 2.10.1 on every locked Python package (runtime and dev, hashed); `npm audit --audit-level=high` on the dashboard lock | locked versions | pip-audit: any known vulnerability (it has no severity filter); npm: High and above | job log; the Security tab shows dependency alerts through Dependabot alerts (repository setting) |

`.github/scripts/sarif_gate.py` does the High check for CodeQL and gitleaks, after the upload, so findings reach the Security tab even when the job fails. gitleaks ignores the evaluation corpus and `sandbox/` (`.gitleaks.toml`) and three fake values in `tests/test_dockerfile.py` (`.gitleaksignore`, by fingerprint: a new fake needs its own line).

Checked locally (2026-12-18): gitleaks on the full history with this config finds nothing; a planted GitHub token in a new commit fails the gate and the report does not contain the value. pip-audit passes on the lock and fails with `jinja2==2.10` added (12 advisories). npm audit fails with `lodash@4.17.15` added (High). The gate fails a CodeQL-shaped result scored 9.8 and passes 6.1 or suppressed ones. CodeQL itself only runs in CI.

## Image publishing (P7-03)

On every push to `main` (a merged pull request), `ci.yml` runs all checks again, and then the `publish` job pushes `ghcr.io/shayan-bhowmik/redline-api:<full commit SHA>`:
- It pushes the **exact image the `image` job scanned**: that job saves it as a short-lived artifact (1 day) and `publish` loads it. A rebuild could differ, because the runtime stage runs `apt-get upgrade`.
- `publish` needs `backend` and `image` to pass, is the only job with `packages: write` (no other permission, no checkout, no repository code), logs in with the run's `GITHUB_TOKEN` and logs out after the push. The digest is written to the run summary.
- Tags are commit SHAs only, no `latest`: a tag always means one build.
- Built with `--provenance=false`, so the image is one plain manifest. The first publish (run 50316887214) uploaded every layer, then GHCR answered "denied" to the index that also carried a provenance attestation. That run also had `packages: write` alone, so `contents: read` was added too, as in GitHub's own example.
- Labels: `org.opencontainers.image.source` (links the package to this repository) and `org.opencontainers.image.revision`.
- Pull request runs never publish, and a newer push does not cancel a publish in progress.

GitHub's docs (read 2026-12-18): a package pushed by a workflow with `GITHUB_TOKEN` is linked to that repository automatically and inherits its access permissions but **not its visibility**; a new package starts **private**. In practice, ours was created **Public** (it is linked to this public repository), which is free and lets Render pull without credentials. Container registry storage and bandwidth are "currently free" (one month's notice before any change); public packages are free; on the free plan, private usage beyond the quota is blocked, not billed, when no payment method is on file. Limits: 10 GB per layer, 10-minute upload timeout. Visibility is decided in P7-04 (Render pulling the image); GitHub's docs indicate a public package cannot be made private again.

## Image signing (P7-10)

The `publish` job signs the image's digest with **cosign v3.1.7, keyless** (`sigstore/cosign-installer` v4.1.4, pinned by SHA). With `id-token: write`, GitHub's OIDC token gets a short-lived certificate from Sigstore's public Fulcio service; nothing to store, no key to leak, no cost. The signature is stored in GHCR next to the image, and an entry goes to Sigstore's public Rekor transparency log (it names the repository, workflow and commit, all public already).

Before any deploy, `.github/scripts/verify_image.sh <commit>` runs `cosign verify` on `ghcr.io/shayan-bhowmik/redline-api:<commit>` and requires all of:
- issuer `https://token.actions.githubusercontent.com`;
- identity `https://github.com/Shayan-Bhowmik/Redline/.github/workflows/ci.yml@refs/heads/main` (signed by this repository's CI on `main`, not by a fork, a pull request or another workflow);
- the signing run's commit equals the commit being deployed (`--certificate-github-workflow-sha`).

No image, no signature or a wrong signer stops the deploy before Render's deploy hook is called. It runs in the CI `deploy` job (after approval, before the hook) and in the rollback's **Check the commit** job (before approval).

**What it proves, and what not (owner decision 2026-12-19):** Render builds production from the same Git commit (P7-04), not from the signed image. So the gate proves that this commit passed CI, was scanned and was signed by `ci.yml` on `main` before it is deployed; it does not prove that Render's own build is byte-for-byte that image. Images published before P7-10 are unsigned, so neither deploys nor rollbacks to those commits pass.

## Repository settings as code (P7-12)

The `main` ruleset (required checks, pull requests, no force push or deletion) and the `prod_env` environment (owner approval, `main` only) are defined in `infra/github/main.tf` (GitHub provider 6.13.0, adopted with `import` blocks). The owner runs Terraform locally with a short-lived fine-grained token (Administration and Environments, this repository only), never stored in a file. State is local and git-ignored; losing it is harmless, the imports adopt the live settings again. Changes go through a pull request, then `plan` and `apply` from `main`; a manual change on GitHub shows as drift. Runbook: `infra/github/README.md`.

## Scheduled workflows (P6-09)

- `keepalive.yml`: `permissions: {}` and no checkout; it only calls `GET /health/db`, which answers `{"status": "ok"}` or 503 `{"status": "unavailable"}` and logs only the error type, never the driver message (it can name the host and user).
- `uptime.yml`: `contents: read` and `issues: write` only, so the job token can open and close its issue. Checkout is pinned to a full SHA with `persist-credentials: false`. URLs are public and hardcoded; no secrets are used.
- Shortcut: the issue is found by its exact title, so a person opening an issue with that title would see it closed on the next passing run.

## Dashboard security headers (P6-06)

Set for every path by `apps/dashboard/vercel.json` (Vercel adds `Strict-Transport-Security: max-age=63072000` itself):

- `Content-Security-Policy`: `default-src 'self'`; scripts and styles from the site only, plus inline (`'unsafe-inline'`); images `'self' data:`; fonts `'self'` (all fonts are self-hosted); `connect-src 'self'` and the Render API only; `object-src 'none'`; `base-uri 'self'`; `form-action 'self'`; `frame-ancestors 'none'`; `upgrade-insecure-requests`. `'unsafe-inline'` for scripts stays: a static export cannot add per-request nonces, and Next.js writes different inline scripts into every page on every build, so hashes would have to be regenerated into `vercel.json` per build. Accepted risk (threat model, P8-02/P8-03). React escapes all API data (no raw HTML), so an injected script needs a bug first.
- `X-Frame-Options: DENY` (older browsers; CSP `frame-ancestors` for the rest), `X-Content-Type-Options: nosniff`, `Referrer-Policy: strict-origin-when-cross-origin`, `Permissions-Policy` turning off camera, microphone, geolocation, payment and USB, `Cross-Origin-Opener-Policy: same-origin`.
- If the API URL changes, update `connect-src` in `vercel.json` too, or the dashboard cannot reach it.

Checked locally (2026-12-17) by serving the export with these exact headers (API host swapped for the local mock): landing with the 3D hero, sign-in, overview, analytics, repositories, reviews and a review detail loaded with no CSP violations and no console errors.

## Dashboard sign-in (P4-03)

See [ADR-004](adr/ADR-004-dashboard-sign-in.md). The GitHub App's user authorization with state (CSRF) and PKCE S256; the flow cookie is HttpOnly, SameSite=Lax, path `/auth/github`, 10 minutes. The dashboard gets a single-use 60-second code (stored only as SHA-256) and swaps it for a 1-hour HS256 token kept in memory. The GitHub user token is used once to read the profile and never stored. The callback is set in the app's settings as "Redirect URI" (`http://127.0.0.1:8000/auth/github/callback` for development); wildcard matching, "Request user authorization (OAuth) during installation" and device flow stay off.

