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

Not secret, but kept in `.env` with the rest: `GITHUB_APP_CLIENT_ID` (the app's **Client ID**, starting with `Iv`, not the numeric App ID: the app JWT accepts either, but GitHub's sign-in page answers 404 to the App ID; used as JWT `iss` and as the sign-in client ID), `API_PUBLIC_URL` and `DASHBOARD_URL` (sign-in redirects; the dashboard target is fixed by configuration, so the callback cannot be turned into an open redirect).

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
