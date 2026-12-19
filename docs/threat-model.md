# Threat model (P8-02)

STRIDE model of Redline as deployed on 2026-12-19. Every threat lists either a **mitigation that exists today** (with where it lives) or an **accepted risk** (with the reason). Details of each control are in [security-config.md](security-config.md); this document is the map from threats to them.

STRIDE: **S**poofing, **T**ampering, **R**epudiation, **I**nformation disclosure, **D**enial of service, **E**levation of privilege.

## System and trust boundaries

```
GitHub (webhooks, API)  ──HMAC-signed POST──▶  API on Render (FastAPI, one container)
        ▲                                        │  job queue, reviews, users
        │ installation token (1 h)               ▼
        └──────────── worker ◀──────────  Supabase Postgres (role redline_app, RLS)
Browser ──static files──▶ Vercel (dashboard)
Browser ──bearer token, CORS allowlist──▶ API
GitHub Actions ──▶ GHCR (signed image) ──verify──▶ Render deploy hook / Vercel (owner approval)
```

Boundaries: (1) the internet to `/webhook`; (2) the browser to the API; (3) pull request content into the analyzers; (4) the API to Postgres; (5) CI to registries and hosting; (6) the owner's accounts on GitHub, Render, Supabase and Vercel.

**Assets:** the GitHub App private key and webhook secret; users' dashboard tokens; stored reviews and findings (they point at weaknesses in users' repositories); the database credentials; the ability to post reviews as `redline-gate[bot]`; the production deploy path.

**Out of scope:** GitHub's, Render's, Supabase's and Vercel's own platforms; the code in reviewed repositories (Redline only reads it).

## 1. Webhook endpoint (`POST /webhook`)

| | Threat | Mitigation or accepted risk |
|---|---|---|
| S | A forged delivery triggers reviews or fills the queue | **Mitigated.** HMAC-SHA256 over the raw body with `GITHUB_WEBHOOK_SECRET`, `hmac.compare_digest`, checked before the body is parsed; 401 otherwise; no secret configured fails closed with 500 (`signature.py`, P1-03). |
| T | A captured delivery is replayed | **Mitigated.** `X-GitHub-Delivery` is stored after the signature passes (primary key); a repeat is answered 200 and not processed (P1-05). Recording only after verification stops unsigned requests from pre-claiming IDs. |
| T | Redline reacts to its own comments and loops | **Mitigated.** Events sent by the app's own bot are ignored; only `pull_request` opened, synchronize and reopened are queued (`events.py`). |
| R | No record of what was received | **Mitigated.** Delivery IDs are stored for 7 days and logged; GitHub keeps its own delivery log for the app. |
| I | Logs leak the signature or secret | **Mitigated.** Rejections log the delivery ID only; a test checks logs at DEBUG level (P1-03, P6-05). |
| D | A flood of signed deliveries, or huge pull requests, exhausts the free service | **Mitigated in part.** Unsigned requests are rejected before parsing. Per repository: at most 30 reviews a day; per review: 2,000 changed lines per file, 10,000 in total, 50 findings shown (P3-05). **Accepted:** there is no per-IP limit on `/webhook` itself; Render free has no WAF, and only GitHub holds the secret. |
| D | Deliveries are lost while Render sleeps | **Mitigated.** Startup and every-5-minute redelivery of failed deliveries through the app's JWT (P6-08, verified live 2026-12-19). |

## 2. GitHub App private key and installation tokens

| | Threat | Mitigation or accepted risk |
|---|---|---|
| S | A stolen private key lets someone act as `redline-gate[bot]` on every installation | **Mitigated.** The key exists only in Render's environment and on the owner's machine outside the repository; `*.pem` is git-ignored; gitleaks scans every commit's history (P7-06). Rotation without downtime is documented. **Accepted:** Render's environment is the single store; anyone with the owner's Render account can read it (see section 8). |
| E | The app can do more than it needs | **Mitigated.** Least privilege: Contents read, Metadata read, Pull requests write; no organization or account permissions; installable only on the owner's account; installed on two repositories. |
| I | Tokens leak through logs or storage | **Mitigated.** JWTs and installation tokens are kept in memory only (1-hour tokens, refreshed under a lock) and never logged; a test checks DEBUG logs (P1-07). |
| T | A stolen installation token is reused | **Accepted.** It expires within 1 hour and is limited to the app's permissions on the installed repositories. |

## 3. Dashboard sign-in and tokens (OAuth)

| | Threat | Mitigation or accepted risk |
|---|---|---|
| S | Login CSRF or an intercepted authorization code | **Mitigated.** State in an HttpOnly, SameSite=Lax cookie compared in constant time, PKCE S256, 10-minute flow (ADR-004, P4-03). |
| S | Open redirect sends the one-time code to an attacker's site | **Mitigated.** The callback returns only to `DASHBOARD_URL` or to a per-commit preview of this Vercel project, whose random part nobody else can choose; checked at login and again at the callback (P7-09). |
| I | The code or token is exposed in the URL or storage | **Mitigated.** The code in the redirect is single-use, valid 60 seconds and stored only as SHA-256; the dashboard token (HS256, 1 hour) is kept in memory, not in cookies or local storage; the GitHub user token is used once and never stored. |
| E | Cross-site requests ride on the user's session | **Mitigated.** The API takes only a bearer token, never cookies across sites (`allow_credentials=False`); CORS allows only the production URL and this project's previews (P4-08, P7-09). |
| I | Cross-site scripting on the dashboard steals the in-memory token | **Mitigated in part.** React escapes all API data (no raw HTML), CSP limits scripts to the site and connections to the API, `frame-ancestors 'none'` (P6-06). **Accepted:** the CSP keeps `'unsafe-inline'` for scripts, because a static export cannot add nonces; an injection bug would be needed first. |
| S | A look-alike Vercel branch URL from another account calls the API | **Accepted** (owner decision 2026-12-19). It can call the API, but without a sign-in done on that site it has no token; sign-in never returns to branch URLs. |
| R | A user denies changing settings | **Accepted.** Dashboard settings changes are not audited: the repository row keeps only the current value, with no author or time. Only GitHub admins of the repository can change them, and settings in `.redline.yml` go through pull requests instead. |

## 4. Tenant isolation

| | Threat | Mitigation or accepted risk |
|---|---|---|
| I | A signed-in user reads another user's repositories, reviews or findings | **Mitigated.** Access is read from GitHub with the user's token at every sign-in (`/user/installations` and their repositories); every query joins through `user_repositories`; another user's repository answers 404. `test_api_security.py` fails if a route is added without a cross-tenant probe or an explicit public mark (P4-04, P4-08). |
| E | A user with read access changes settings or starts reruns | **Mitigated.** Changing settings and reruns need GitHub `admin` on the repository; otherwise 403. Reruns count toward the daily cap. |
| E | A user keeps access after losing it on GitHub | **Accepted.** Access is refreshed at sign-in, so a removed user can read the dashboard until their token expires (at most 1 hour). |
| D | One user floods the API | **Mitigated.** 120 requests per user per minute, then 429 with `Retry-After` (in-process: right for one Render instance). Inputs are bounded (IDs, limits, 64 KB settings body). |

## 5. Untrusted pull request content

Anyone who can open a pull request on an installed repository controls the files Redline analyzes and some of the text in its comments.

| | Threat | Mitigation or accepted risk |
|---|---|---|
| E | Analyzed code runs on the server | **Mitigated.** Nothing is executed: Python is only parsed with `ast.parse`, workflows with `yaml.compose` and `SafeLoader` (a node tree, no objects built), Terraform with python-hcl2 into a syntax tree, Dockerfiles with a small line parser. There is no `eval`, `exec` or subprocess on file content. |
| D | A crafted file (deep nesting, huge file) crashes or stalls the worker | **Mitigated in part.** Files over 2,000 changed lines and reviews over 10,000 are skipped; parser errors and `RecursionError` are caught and the analyzer is skipped for that file, logging only the error type; a failing job retries at most 5 times with backoff. **Accepted:** there is no per-file time limit, so a pathological file inside the size limits could slow the single worker until the job is retried and dropped. |
| T | A pull request switches off the rules that would flag it | **Mitigated.** `.redline.yml` is read from the base branch, so a change to it applies only after it is merged; an invalid file is ignored as a whole (P2-10). |
| T | Pull request text injects Markdown or fake content into Redline's comments | **Mitigated in part.** Values quoted from files go through `code()` (inline code with a safe fence, single line, length-limited); comments carry a hidden marker, and only threads started by the app's bot with that marker are treated as Redline's (P3-04). **Accepted:** the attacker can only shape comments on their own pull request. |
| I | Secrets found in a pull request are repeated in comments, logs, the database or the dashboard | **Mitigated.** Secret findings are redacted in messages (FR-19) before they are posted or stored; parser errors log only the type; the dashboard's code context passes every line through `mask_secrets` and is read from GitHub on request, never stored (P5-07). |
| D | Many pushes cost GitHub API quota or free-tier hours | **Mitigated.** 30 reviews per repository per day, a re-push of the same head is not reviewed twice, and drafts are skipped. |

## 6. Supabase Data API

| | Threat | Mitigation or accepted risk |
|---|---|---|
| I | Data read over Supabase's public REST API with the project's public key | **Mitigated three ways (P6-03).** The Data API is turned off; every privilege in `public` is revoked from `anon`, `authenticated` and `service_role`, including defaults for future objects; RLS is on everywhere with policies only for `redline_app`. The anon and service-role keys are not used or stored anywhere. |
| E | A Supabase `SECURITY DEFINER` function is called by API roles | **Mitigated.** `EXECUTE` on functions in `public` is revoked from `PUBLIC`, and from future functions (migration `6f10557f4601`); Security Advisor shows no errors. |
| T | A new table ships without these protections | **Mitigated.** `test_db_security.py` (Postgres in CI) and `scripts/check_db_security.py` fail for a table without RLS, policy and grants. |

## 7. The database role and data

| | Threat | Mitigation or accepted risk |
|---|---|---|
| E | A bug or SQL injection in the API changes the schema or reads migration state | **Mitigated.** The API connects as `redline_app`: rows only (select, insert, update, delete), no DDL, no TRUNCATE, no BYPASSRLS, no access to `alembic_version`. All queries go through SQLAlchemy with bound parameters. Migrations run as `postgres` by the owner only. |
| I | The connection is read in transit | **Mitigated in part.** `sslmode=require` and "Enforce SSL" on Supabase. **Accepted:** the server certificate is not verified (`verify-full` would need Supabase's CA in the image). |
| I | `DATABASE_URL` leaks | **Mitigated.** Only in Render's environment and the password manager; never logged (the health check logs the error type only); rotation documented. |
| D | Data is lost (no backups on the free plan) or the project pauses | **Mitigated in part.** Keep-alive every day (P6-09); stored data is review history, and GitHub keeps every posted review. **Accepted:** no automatic backups or point-in-time recovery on Supabase Free; settings export (P6-10) covers repository settings. Reviews older than 90 days are deleted on purpose (FR-33). |

## 8. Hosting and owner accounts (GitHub, Render, Supabase, Vercel)

| | Threat | Mitigation or accepted risk |
|---|---|---|
| S | Someone takes over an owner account and reads secrets or deploys code | **Owner control.** Two-factor authentication on all four accounts (owner confirmed 2026-12-19). No payment method on any account, so a takeover cannot run up costs (ADR-002). |
| T | Production changes without review | **Mitigated.** `main` requires pull requests and nine passing checks (ruleset managed in `infra/github/main.tf`, P7-12); Render and Vercel production deploy only from the `prod_env` environment after the owner's approval, from `main` only (P7-04, P7-05); Vercel's own builds of `main` are turned off. |
| E | CI secrets reach code from pull requests | **Mitigated.** The deploy hook and Vercel token are secrets of `prod_env`, readable only by approved jobs on `main`; pull request runs never publish or deploy; workflows set least-privilege `permissions`, and every checkout uses `persist-credentials: false`. |
| R | Who deployed what is unclear | **Mitigated.** Every deploy is a workflow run with its approval recorded by GitHub; `/health` and the dashboard's meta tag report the deployed commit. |
| D | Free tier limits stop the service | **Accepted.** Render sleeps after 15 minutes (about a minute to wake; deliveries recovered by P6-08) and suspends free services if 750 hours a month are used up; Supabase pauses after a week idle (keep-alive). Hourly uptime checks open an issue when the API is down. |
| I | Vercel previews expose the dashboard | **Mitigated.** Vercel Authentication protects every preview; previews call the production API and show data only after a real sign-in. |

## 9. Supply chain (actions, images, analyzer dependencies)

| | Threat | Mitigation or accepted risk |
|---|---|---|
| T | A third-party GitHub Action is changed under its tag | **Mitigated.** Every `uses:` is pinned to a full commit SHA (Redline's own GHA001 checks this on pull requests); scanners run from vendor images pinned by digest. **Accepted:** pins are updated by hand (no Dependabot version updates), so they can fall behind on fixes. |
| T | A vulnerable or malicious Python or npm dependency | **Mitigated.** `uv.lock` with hashes and `package-lock.json`; pip-audit and `npm audit` fail CI on known vulnerabilities, also weekly on unchanged code (P7-06). **Accepted:** a new malicious release is not detected until it has an advisory; versions change only through reviewed pull requests. |
| T | The parsers that read untrusted files (PyYAML, python-hcl2, Lark) have a bug | **Mitigated in part.** They are locked versions covered by the dependency audit, and they only build syntax trees (no code runs). **Accepted:** a parser crash is caught per file; a parser vulnerability without an advisory is not. |
| T | A vulnerable or tampered container image | **Mitigated.** Base image pinned by digest; hadolint; Grype fails on fixable High or Critical vulnerabilities; SBOM per build (P7-02); the published image is the scanned one, tagged by commit; keyless cosign signature, verified before every deploy and rollback (P7-03, P7-10). **Accepted** (owner decision 2026-12-19): Render builds production from the same Git commit instead of running the signed image, so the signature proves the commit passed CI, not that Render's build is identical. |
| I | Secrets committed to the repository | **Mitigated.** gitleaks on every pull request and push, failing on any finding; GitHub push protection; `.env`, keys and Terraform state are git-ignored. |
| T | Repository protection is changed by hand | **Mitigated.** Settings are code (P7-12); a manual change shows as drift in `terraform plan`. |

## Accepted risks (summary)

| Risk | Why accepted |
|---|---|
| No per-IP rate limit on `/webhook` | Unsigned requests are rejected before any work; adding a WAF costs money. |
| A stolen installation token works for up to 1 hour | GitHub's fixed token lifetime; permissions are minimal. |
| `'unsafe-inline'` scripts in the dashboard CSP | A static export cannot use nonces; React escaping is the main defense. |
| Look-alike Vercel branch URLs can call the API | They get no token; sign-in never returns to them (owner decision). |
| Lost access lasts until the 1-hour token expires | Access is re-read at every sign-in. |
| No audit trail for dashboard settings changes | Only repository admins can change them; `.redline.yml` changes are reviewed in pull requests. |
| No per-file analysis time limit | File and review size limits and job retries bound the damage. |
| Markdown shaping in comments on one's own pull request | Values are fenced and length-limited; the effect stays in that pull request. |
| Database TLS without certificate verification | `verify-full` needs the CA in the image; the pooler connection is encrypted. |
| No automatic database backups | Free plan; GitHub keeps every posted review; settings can be exported. |
| Free-tier sleep, pause and monthly hour limits | Zero-cost constraint (ADR-002); recovery and monitoring are in place. |
| Action pins updated by hand | Pins stop silent changes; updates go through pull requests. |
| Render builds from Git, not the signed image | Owner decision in P7-04 and P7-10. |

## Owner-side controls

These cannot be checked from the repository; the owner confirmed them on 2026-12-19:

1. Two-factor authentication is on for the GitHub, Render, Supabase and Vercel accounts.
2. No payment method is on file at Render, Supabase or Vercel.
3. Dependabot alerts are on in the repository settings (Settings → Code security).
4. Both GitHub Apps have only Contents read, Metadata read and Pull requests read and write, and only the Pull request event.
