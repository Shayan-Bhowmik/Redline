# Recreate the hosted setup from scratch

Every step to rebuild production (or your own copy from a fork) on free plans, in the order the pieces depend on each other, with a check after each. Why each setting is what it is: [deploy.md](deploy.md), [security-config.md](security-config.md), ADRs [006](adr/ADR-006-database-access.md) and [007](adr/ADR-007-deploy-pipeline.md).

**Never add a payment method** to Render, Supabase or Vercel. If any signup asks for a card, stop.

**Tested:** these are the steps that built production between 2026-12-16 and 2026-12-18 (P6-03 to P7-05, each checked then, see `docs/PROGRESS.md`), put in one order. The whole sequence has not been repeated end to end on new accounts: that would need a second Supabase project (one of the two free ones) and a second Render service sharing the 750 free hours.

Time: about 2 hours. You need: a GitHub account, Render, Supabase and Vercel accounts (sign in with GitHub), and this repository cloned with `uv` installed (README "Quick start").

## 1. Repository

1. For your own copy: fork the repository. It must stay **public**: Render deploys a public repository without access to your account, and GitHub Actions, GHCR and code scanning are free only for public repositories.
2. For a fork, change the hardcoded addresses after steps 4 and 6 give you yours:

| File | What |
|---|---|
| `.github/workflows/ci.yml` | Render `/health` URL (deploy job, 2 places), Vercel URL (deploy-dashboard, 2 places) |
| `.github/workflows/rollback.yml` | Render `/health` URL (2 places) |
| `.github/workflows/uptime.yml`, `keepalive.yml` | Render and Vercel URLs |
| `apps/dashboard/vercel.json` | `connect-src` in the Content-Security-Policy: your Render URL |
| `apps/dashboard/src/lib/site.ts` | `REPO_URL` |
| `infra/github/main.tf` | `owner` and `username` |

Check: `git grep -n "redline-api-b9tc\|redline-dashboard-alpha\|Shayan-Bhowmik" -- .github apps/dashboard infra` lists nothing.

## 2. Supabase database

1. Supabase → **New project**, plan **Free**. Pick the region you will also use on Render (it cannot change later): Oregon = `us-west-2`, Ohio = `us-east-2`, Virginia = `us-east-1`, Frankfurt = `eu-central-1`, Singapore = `ap-southeast-1`. Save the database password in your password manager.
2. **Integrations → Data API**: turn **Enable Data API** off.
3. **Database settings → SSL configuration**: turn **Enforce SSL on incoming connections** on.
4. **Connect** (top bar) → **Session pooler**: copy the URI. It looks like `postgresql://postgres.<ref>:<password>@aws-<n>-<region>.pooler.supabase.com:5432/postgres`. Add `?sslmode=require`.
5. Put it in a file **outside the repository**, for example `C:\Users\<you>\Documents\redline-owner.env`, as one line: `DATABASE_URL=<that URI>`.
6. Apply the migrations as the owner (creates the tables, the `redline_app` role, row-level security and revokes the Data API roles):
   ```powershell
   uv run --directory apps/backend --env-file C:\Users\<you>\Documents\redline-owner.env alembic upgrade head
   ```
   Check: the last line names the newest migration, no error.
7. **SQL Editor**, run (do not save the query; use a new random password of letters and digits):
   ```sql
   ALTER ROLE redline_app WITH LOGIN PASSWORD '<new password>';
   ```
8. Make a second file, `redline-prod.env`, with the app's URL: the same as step 4 but user `redline_app.<ref>` and the new password. This is the production `DATABASE_URL`.
9. Check both roles:
   ```powershell
   uv run --directory apps/backend --env-file C:\Users\<you>\Documents\redline-owner.env python scripts/check_db_security.py
   uv run --directory apps/backend --env-file C:\Users\<you>\Documents\redline-prod.env python scripts/check_db_security.py
   ```
   Check: both end without a problem listed. **Advisors → Security Advisor**: no errors.

## 3. GitHub App

GitHub → **Settings → Developer settings → GitHub Apps → New GitHub App**:

| Field | Value |
|---|---|
| Name | Your choice (the slug is shown after creating it) |
| Homepage URL | Your repository URL |
| Callback URL | `https://example.invalid/auth/github/callback` for now (step 5 sets the real one) |
| Request user authorization (OAuth) during installation | Off |
| Enable Device Flow | Off |
| Webhook | Active; URL `https://example.invalid/webhook` for now; secret: 32 random bytes as hex |
| Permissions | Repository: Contents read-only, Metadata read-only, Pull requests read and write. Nothing else |
| Subscribe to events | Pull request |
| Where can this GitHub App be installed? | Only on this account |

Then on the app's page: note the **Client ID** (starts with `Iv`, not the numeric App ID) and the **slug**; **Generate a new client secret**; **Generate a private key** (a `.pem` downloads). Base64 the key on one line:

```powershell
[Convert]::ToBase64String([IO.File]::ReadAllBytes("C:\Users\<you>\Downloads\<app>.private-key.pem"))
```

Keep the secret, key and webhook secret in your password manager; delete the `.pem` from Downloads.

## 4. Render (backend)

1. Render → **New → Web Service → Public Git Repository**: your repository URL, branch `main`.
2. Settings: Language **Docker**, Root Directory `apps/backend`, Dockerfile path `./Dockerfile`, instance type **Free**, the region matching Supabase, Health Check Path `/health`.
3. **Environment**, one variable each (values from steps 2 and 3; generate `AUTH_TOKEN_SECRET` as 48 random characters):

| Variable | Value |
|---|---|
| `DATABASE_URL` | The `redline_app` URL from `redline-prod.env` |
| `GITHUB_APP_CLIENT_ID`, `GITHUB_APP_SLUG` | From the app's page |
| `GITHUB_APP_CLIENT_SECRET`, `GITHUB_WEBHOOK_SECRET` | From step 3 |
| `GITHUB_APP_PRIVATE_KEY_BASE64` | The base64 line from step 3 |
| `AUTH_TOKEN_SECRET` | 48 random characters |
| `API_PUBLIC_URL` | `https://<service>.onrender.com` (shown at the top once created; set it after the first deploy if needed) |
| `DASHBOARD_URL`, `CORS_ALLOWED_ORIGINS` | `https://<your-project>.vercel.app` (step 6; a placeholder until then) |

4. Create the service. Check: the deploy log ends with the service live, and `https://<service>.onrender.com/health` answers `{"status":"ok",...}`; `/health/db` answers `{"status":"ok"}`. If it logs "refusing to start, fix these settings", it names the ones to fix.
5. A service built from a public repository deploys only by hand or by deploy hook, so production changes only through the approved CI job. **Settings → Deploy Hook**: copy it into your password manager; it is a secret.

## 5. Point the app at Render

GitHub App settings: Callback URL `https://<service>.onrender.com/auth/github/callback`, Webhook URL `https://<service>.onrender.com/webhook`. Save.

Check: the app's **Advanced → Recent Deliveries** shows a `ping` with a green check after you **Redeliver** it.

## 6. Vercel (dashboard)

1. Vercel (Hobby) → **Add New → Project** → import the repository (give Vercel's GitHub app access to this repository only).
2. Root Directory `apps/dashboard`, framework **Next.js**. Environment variables for Production and Preview, type plain (not Secret): `NEXT_PUBLIC_API_URL=https://<service>.onrender.com`, `NEXT_PUBLIC_SITE_URL=https://<project>.vercel.app`.
3. Deploy. Keep **Settings → Deployment Protection → Vercel Authentication** on (previews need a Vercel login).
4. Back on Render, set `DASHBOARD_URL` and `CORS_ALLOWED_ORIGINS` to the Vercel production URL; optionally `CORS_PREVIEW_VERCEL_PROJECT` and `CORS_PREVIEW_VERCEL_SCOPE` for previews ([deploy.md](deploy.md#pull-request-previews-p7-09)). Save and deploy.

Check: `https://<project>.vercel.app/` loads, `/demo/` shows the four reviews, and **Sign in** returns you signed in to `/app`.

## 7. Install and try it

1. GitHub App page → **Install App** → your account → **Only select repositories** → a test repository.
2. In that repository, open a pull request that adds the files from one folder of `sandbox/demos/` at its root.
3. Check: within a minute (two on a cold start), `<slug>[bot]` posts a review whose comments match the same section of `/demo/`. The dashboard lists the review.

## 8. Approval-gated deploys

1. Repository **Settings → Environments → New environment** `prod_env`: **Required reviewers** yourself; **Deployment branches** selected branches, `main`.
2. In `prod_env`: secret `RENDER_DEPLOY_HOOK` (step 4.5); secret `VERCEL_TOKEN` (Vercel → Account Settings → Tokens, scoped to this project); variables `VERCEL_ORG_ID` and `VERCEL_PROJECT_ID` (from `apps/dashboard/.vercel/project.json` after `npx vercel@69.5.0 link` in `apps/dashboard`, the CLI version CI uses, or the project's settings).
3. Vercel → project → **Settings → Git**: production deploys of `main` are off already (`vercel.json`), so production changes only through CI.
4. Branch protection: apply `infra/github` with Terraform ([its README](../infra/github/README.md)), or create the ruleset by hand: pull request required, no force push or deletion, the 9 required checks named there.
5. **Settings → Code security**: Dependabot alerts on, secret scanning push protection on.

Check: merge a small pull request. CI runs, `publish` signs the image, `deploy` waits for your approval, then reports `Render is serving <commit>`; approve `deploy-dashboard` and it reports the same commit on Vercel.

## 9. After setup

- **Scheduled workflows** (`keepalive.yml`, `uptime.yml`) start on their own; run each once by hand (**Actions → Run workflow**) and expect green.
- **Settings backup:** after configuring repositories in the dashboard, export them ([deploy.md](deploy.md#settings-backup-p6-10)).
- **Keep in your password manager:** both `.env` files' URLs, the app's client secret, private key and webhook secret, the deploy hook, the Vercel token, `AUTH_TOKEN_SECRET`. If one leaks, rotate it ([runbook](runbook.md#rotated-keys)).
