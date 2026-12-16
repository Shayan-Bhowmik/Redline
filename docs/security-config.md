# Security configuration

What Redline is allowed to do, and where every secret lives. Grows with each ticket; completed in P8-03. Never put a secret value in this file, only its name and location.

## GitHub Apps

Two separate apps, so development never touches production data or credentials.

| | Development | Production |
|---|---|---|
| Name | Redline Gate Dev (slug `redline-gate-dev`, bot `redline-gate-dev[bot]`) | Redline Gate (slug `redline-gate`, P6-07) |
| Installable on | Only this account (private) | Only this account (private) |
| Installed on | `redline-sandbox` repository only | `Redline` and `redline-sandbox` (P7-08) |
| Webhook URL | A smee.io channel forwarding to `127.0.0.1:8000/webhook` (see [local-webhooks.md](local-webhooks.md)); the channel URL is kept private | Render service URL (P6-07) |

### Permissions (least privilege)

| Scope | Permission | Access | Why |
|---|---|---|---|
| Repository | Contents | Read-only | Read changed files when a patch is missing or truncated |
| Repository | Metadata | Read-only | Mandatory for every GitHub App; repository names and IDs |
| Repository | Pull requests | Read and write | Read the changed files and diff; post the review with inline comments |
| Everything else | - | No access | Not needed |

No organization or account permissions. "Request user authorization (OAuth) during installation" is off; dashboard login uses a separate OAuth app (P4-03).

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
- Event filter and loop guard (`redline/events.py`): only `pull_request` with action `opened`, `synchronize` or `reopened` is accepted (202). Drafts are skipped. Events whose `sender.login` is the app's own bot (`<GITHUB_APP_SLUG>[bot]`, compared case-insensitively) are ignored, so Redline never reacts to its own activity. Everything else gets 200 and nothing happens. A missing `GITHUB_APP_SLUG` fails closed with 500.
- The body is never parsed in the webhook handler before verification passes: JSON is parsed only after the signature passes (unsigned malformed JSON gets 401, signed malformed JSON gets 400).

## GitHub App authentication

- `redline/github_app.py` signs a JWT with the app private key (RS256; `iat` 60 s in the past, `exp` 9 minutes later, `iss` = Client ID) and exchanges it at `POST /app/installations/{id}/access_tokens` for an installation token (valid 1 hour).
- Installation tokens are cached in memory per installation and refreshed 5 minutes before `expires_at`, under a lock so concurrent workers refresh once. Nothing is written to disk or the database.
- Neither the JWT nor tokens are logged; a test checks the log output at DEBUG level. Failed calls raise `httpx.HTTPStatusError`, whose message has the URL and status only.
- API calls send `Accept: application/vnd.github+json` and `X-GitHub-Api-Version: 2026-03-10` (latest per GitHub's API versions page, read 2026-12-14).

## Secrets

| Secret | Purpose | Development | Production |
|---|---|---|---|
| `GITHUB_WEBHOOK_SECRET` | Verifies `X-Hub-Signature-256` on webhooks (P1-03) | Owner's untracked `.env` | Render environment variable (P6-05) |
| GitHub App private key (`.pem`) | Signs the app JWT (RS256) to get installation tokens (P1-07) | File outside the repo; base64 in `.env` as `GITHUB_APP_PRIVATE_KEY_BASE64` | Render environment variable (P6-05) |
| `GITHUB_APP_CLIENT_SECRET` | Exchanges the dashboard sign-in code with GitHub (P4-03, ADR-004) | Owner's untracked `.env` | Render environment variable (P6-05) |
| `AUTH_TOKEN_SECRET` | Signs the 1-hour dashboard tokens (HS256); 32+ random characters, rotating it signs everyone out | Owner's untracked `.env` | Render environment variable (P6-05) |
| Supabase `postgres` password | Database owner: runs migrations only (P6-03) | - | Owner's password manager; in a git-ignored `.env.supabase` only while migrating |
| `redline_app` password | The API's own database role, inside `DATABASE_URL` (P6-03) | - | Owner's password manager; Render environment variable (P6-05) |

Not secret, but kept in `.env` with the rest: `GITHUB_APP_CLIENT_ID` (the app's **Client ID**, starting with `Iv`, not the numeric App ID: the app JWT accepts either, but GitHub's sign-in page answers 404 to the App ID; used as JWT `iss` and as the sign-in client ID), `API_PUBLIC_URL` and `DASHBOARD_URL` (sign-in redirects; the dashboard target is fixed by configuration, so the callback cannot be turned into an open redirect).

## Database (Supabase, P6-03)

Decisions, from Supabase's and Render's docs read on 2026-12-16 (sources listed at the end of this section).

- **Plan:** Free. It costs nothing and is never charged (Supabase: "you will not be charged while using the Free Plan"); going over a quota restricts the project instead of billing it. Never add a payment method. Free has no automatic backups and no point-in-time recovery, and pauses after 7 days with little database activity (P6-09 handles keep-alive; backups are P8).
- **Region:** must match the Render region, and neither can be changed later. Render Oregon = Supabase `us-west-2`, Ohio = `us-east-2`, Virginia = `us-east-1`, Frankfurt = `eu-central-1`, Singapore = `ap-southeast-1`.
- **Connection: the shared pooler (Supavisor) in session mode, port 5432.** The direct connection is IPv6-only on Free (IPv4 is a paid add-on, Pro plan only), and Render's docs say nothing about outbound IPv6; the pooler is IPv4 on every plan. Session mode suits a long-running server and supports prepared statements (transaction mode, port 6543, does not, and is meant for serverless). Host from the project's Connect dialog (`aws-<n>-<region>.pooler.supabase.com`; the number cannot be guessed); username `<role>.<project-ref>`.
- **Pool settings (`redline/db.py`):** session mode gives each client its own server connection, and the Free compute allows 15 per role by default (60 in total). The engine keeps at most 10 (`pool_size=5`, `max_overflow=5`) and pings before use (`pool_pre_ping`), so connections the pooler dropped while Render slept are replaced instead of failing a request. Migrations use no pool.
- **TLS:** `?sslmode=require` on every Supabase URL, and "Enforce SSL on incoming connections" on in the project's database settings. `verify-full` with Supabase's CA certificate would also check the server's identity; shortcut: not done, since it needs the certificate shipped with the image (revisit in P8-03).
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

- **CORS allowlist:** browsers may call the API only from the origins in `CORS_ALLOWED_ORIGINS` (exact scheme, host and port, comma-separated, read at startup). Unset allows none and `*` is ignored. Methods GET, POST and PUT; headers `Authorization` and `Content-Type`; no credentials (the API takes a bearer token, never cookies, across origins). A preflight from any other origin gets 400 and no `Access-Control-Allow-Origin`. Production sets it to the Vercel URL (P6-06); preview domains come with P7-09.
- **Rate limit:** 120 requests per signed-in user per minute (sliding window), then 429 with `Retry-After`. Counted after the token is checked, in the process's memory: right for one Render instance. Reruns also count toward the 20 reviews per repository per day.
- **Input validation:** path IDs must be 1 to 2^31-1 (422 otherwise, never an SQL overflow); the settings body is strict (`enabled` must be a JSON boolean), at most 64 KB, and checked by the same rules as `.redline.yml`; query values are bounded (`limit` 1 to 100, `status` and `range` from fixed lists); cursors that do not decode give 400.
- **Tests:** `apps/backend/tests/test_api_security.py`. It fails when a route is added without being listed as public by design or probed for cross-tenant access.

## Dashboard sign-in (P4-03)

See [ADR-004](adr/ADR-004-dashboard-sign-in.md). The GitHub App's user authorization with state (CSRF) and PKCE S256; the flow cookie is HttpOnly, SameSite=Lax, path `/auth/github`, 10 minutes. The dashboard gets a single-use 60-second code (stored only as SHA-256) and swaps it for a 1-hour HS256 token kept in memory. The GitHub user token is used once to read the profile and never stored. The callback is set in the app's settings as "Redirect URI" (`http://127.0.0.1:8000/auth/github/callback` for development); wildcard matching, "Request user authorization (OAuth) during installation" and device flow stay off.

Rules:

- `.env`, `*.pem` and `*.key` are git-ignored. Only `.env.example` with empty placeholders is committed.
- The webhook secret is random with high entropy (32 random bytes, hex), generated on the owner's machine.
- Private keys never expire; GitHub keeps only the public half. Rotation: generate a new key, update `.env` or the host variable, confirm the app works, then delete the old key in the app settings. Up to 25 keys can exist at once, so rotation needs no downtime.
- Secrets never appear in logs, test fixtures or docs.
