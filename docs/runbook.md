# Runbook

What to do when something breaks in production. Deploy steps are in [deploy.md](deploy.md); secrets and where they live in [security-config.md](security-config.md).

| Situation | Last tried | How |
|---|---|---|
| [Dead jobs](#dead-jobs) | 2026-12-19 | Locally: a job failed 5 times through the real code, was listed, requeued with the SQL below and claimed again (SQLite; the SQL is standard and also valid on Postgres) |
| [Paused Supabase project](#paused-supabase-project) | _pending owner trial_ | |
| [Suspended Render service](#suspended-render-service) | _pending owner trial_ | |
| [Missed webhooks](#missed-webhooks) | 2026-12-19 | Production: two pushes while Render slept, both failed at GitHub; review posted, lost delivery redelivered automatically (P6-08) |
| [Rotated keys](#rotated-keys) | _pending owner trial_ | |
| [Rollback](#rollback) | 2026-12-18 | Production: rolled back to `176ef4b`, then forward to `8474e12`, `/health` confirmed both (P7-07); an unsigned commit was refused on 2026-12-19 (P7-10) |

## First look

While the backend is down, point people to the static demo, https://redline-dashboard-alpha.vercel.app/demo/, which needs no API.


1. `https://redline-api-b9tc.onrender.com/health`: `{"status":"ok","commit":"<sha>"}` means the API is up (the first request after 15 idle minutes takes about a minute).
2. `https://redline-api-b9tc.onrender.com/health/db`: `{"status":"ok"}` means the database answers; 503 `unavailable` means it does not (see the Supabase section).
3. Render → the service → **Logs** and **Events** (deploys, restarts, spin-downs). Log lines carry the delivery ID, never secrets.
4. GitHub → **Actions** (failed CI, deploy or scheduled runs) and **Issues** ("Uptime: Redline is down" is opened and closed by the uptime check).
5. The app's **Advanced → Recent Deliveries** (GitHub → Settings → Developer settings → GitHub Apps → Redline Gate): times there are in your local time zone.

## Dead jobs

A review job that failed 5 times (backoff 30 s, 1, 2, 4 min) is marked `dead`; the log shows `job <id> review dead after 5 attempts delivery=<id>` and the pull request gets no review.

1. Find the cause in Render's log around that time (GitHub API errors, rate limits, a bug). Fix it first, or the job dies again.
2. Supabase → **SQL Editor**, list dead jobs:
   ```sql
   SELECT id, kind, attempts, created_at, last_error FROM jobs WHERE status = 'dead' ORDER BY id DESC LIMIT 20;
   ```
3. Requeue one (replace `<id>`):
   ```sql
   UPDATE jobs SET status = 'pending', attempts = 0, run_after = CURRENT_TIMESTAMP, last_error = NULL WHERE id = <id> AND status = 'dead';
   ```
   Expected: `1 row affected`. The worker picks it up within seconds while the service is awake (open `/health` to wake it). It cannot double-post: a head commit Redline already reviewed is skipped.
4. Alternative without SQL: push a new commit to the pull request (redelivering does not help: the delivery ID is already stored, so it is skipped; the API has `POST /reviews/{id}/rerun` for repository admins, but the dashboard has no button for it yet).

Jobs stuck in `running` for 10 minutes (the process died mid-review) are put back to `pending` automatically.

## Paused Supabase project

Symptoms: `/health` is ok but `/health/db` answers 503, dashboard pages fail to load data, reviews do not run (jobs cannot be claimed), and the daily **Keep-alive** workflow fails. Supabase pauses free projects after a week with little activity; the keep-alive (05:41 UTC daily) normally prevents it.

1. Supabase dashboard → the project: it shows the project as paused with a button to restore (resume) it. Click it; restoring takes a few minutes.
2. Check `https://redline-api-b9tc.onrender.com/health/db` until it answers `{"status":"ok"}`. The API's pool reconnects by itself (connections are checked before use); no redeploy needed.
3. Deliveries that arrived meanwhile were stored only if the database answered; others failed at GitHub and are redelivered by the API within 5 minutes once the database is back (up to 3 days old). Check Recent Deliveries for any still failed, and redeliver them by hand.
4. Run **Actions → Keep-alive → Run workflow** once; expected green.

Free projects have no backups: if a project cannot be restored, create a new one and follow README "Deploy it yourself" steps 2 to 4, then import repository settings from the last export ([deploy.md](deploy.md#settings-backup-p6-10)). Review history is lost, but every posted review stays on GitHub.

## Suspended Render service

Symptoms: `/health` returns a Render error page or does not answer; Render shows the service as **Suspended**. Causes: the workspace used its 750 free instance hours for the month, a manual suspend, or a Render policy action (read the email Render sends).

1. Render dashboard → the service. If it says hours are used up, it resumes at the start of next month; nothing to do but wait (never add a payment method to get it back sooner). Otherwise use the service's resume button.
2. Wait for `/health` to answer with the expected commit.
3. Missed webhooks: the API redelivers failed deliveries from the last 24 hours on startup. For older ones (GitHub keeps deliveries 3 days), redeliver by hand from Recent Deliveries, or push a new commit to the pull request.
4. Close the "Uptime: Redline is down" issue by running **Actions → Uptime check → Run workflow** (it closes itself when the check passes).

## Missed webhooks

Normally automatic: 30 seconds after startup and every 5 minutes, the API asks GitHub for the app's deliveries of the last 24 hours and redelivers each one that never succeeded and never reached it (at most 3 attempts per delivery).

To check or force it:
1. Recent Deliveries: a red entry followed by one tagged **redelivery** with a green check is a recovered delivery. A delivery that failed at GitHub but still got a review was received during the wake-up; that is fine.
2. A red entry older than 24 hours with no redelivery: open it → **Redeliver**. The API skips a delivery ID it already processed and a commit it already reviewed, so redelivering is safe.
3. If every delivery fails with 401, the webhook secrets differ between the app and Render (see [Rotated keys](#rotated-keys)); with 500, a required setting is missing (the log names it).

## Rotated keys

The full procedure for each secret is in [security-config.md](security-config.md#rotation): always create the new value, put it in Render (Environment → edit → save and deploy), confirm, then revoke the old one. Two common cases:

**GitHub App private key (no downtime):**
1. App settings → **Private keys → Generate a private key**; a `.pem` downloads.
2. Base64 it on one line in PowerShell: `[Convert]::ToBase64String([IO.File]::ReadAllBytes("C:\path\to\key.pem"))`, and paste the result into Render as `GITHUB_APP_PRIVATE_KEY_BASE64`. Save and deploy.
3. Confirm: `/health` shows the new deploy, then push a commit to a sandbox pull request; expected a new review.
4. App settings → delete the **old** key (the one with the older creation date). Delete the downloaded `.pem` or keep it offline.

**Webhook secret (deliveries fail until both sides match):**
1. Generate 32 random bytes as hex.
2. Set it in the app's settings (Webhook secret) and in Render's `GITHUB_WEBHOOK_SECRET`, one right after the other; save and deploy.
3. Deliveries in between fail with 401 and are redelivered automatically once both match.

**If a secret leaked:** rotate it at once, then check Render's logs, Recent Deliveries and Supabase's logs for use since the leak.

## Rollback

Full steps: [deploy.md, Rollback](deploy.md#rollback-p7-07). In short: **Actions → Rollback backend → Run workflow** with the full 40-character SHA of a good commit on `main`. The check job runs first without approval: the commit must be on `main`, from P7-04 or later, and its image must carry a valid signature from CI (P7-10 or later). Approve in `prod_env`; the job waits until `/health` reports that commit. Migrations stay applied; the dashboard is not rolled back.

## Failed deploy

- **Deploy job fails at "Verify the image signature":** the image for that commit was not published or signed (the publish job failed). Re-run the failed CI jobs; never skip the check.
- **Deploy job times out waiting for `/health`:** Render's build or health check failed, so Render kept the previous version. Read the deploy's log in Render. A common cause is code that needs a migration that was not applied: apply it ([deploy.md](deploy.md#backend-on-render-p6-04)) and re-run the job.
- **Dashboard deploy fails at `vercel pull`:** `VERCEL_TOKEN` must be a secret of the `prod_env` environment, not of the repository.
