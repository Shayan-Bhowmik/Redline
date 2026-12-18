# End-to-end run on the sandbox (P3-06)

This runs the full flow on a real pull request: GitHub → smee tunnel → webhook → job queue → worker → analyzers → review on GitHub. You then record the run so CI can replay it offline with `tests/test_e2e.py`.

## What the replay covers

`tests/test_e2e.py` replays each file in `apps/backend/tests/fixtures/e2e/`. For each one it:
1. posts a signed `pull_request` webhook to the real FastAPI app;
2. runs the queued job through the real worker, settings, file selection and analyzers;
3. checks that the review Redline posts matches, byte for byte, the review Redline really posted on GitHub: the summary and every inline comment's path, line, side and body.

GitHub's responses come from the recording. Host name lookups are blocked during the test, so any real network call fails it.

The replay always acts as a first review: no earlier reviews and no review threads. Re-review and thread resolution are still covered only by mocked tests (`test_rereview.py`).

The recorder (`apps/backend/scripts/record_e2e.py`) keeps only the fields Redline reads:
- file name, status, counts and patch;
- file type, encoding, size and content;
- GitHub's error message.

It drops every URL, token and account field. `test_recorder_round_trip` checks this.

If a later change alters the review text on purpose, record again. A replay failure means the review changed.

## Steps

You need the root `.env` with the development app's values (`GITHUB_APP_CLIENT_ID`, `GITHUB_APP_SLUG`, `GITHUB_APP_PRIVATE_KEY_BASE64`, `GITHUB_WEBHOOK_SECRET`, `DATABASE_URL`) and your smee channel URL, as in `docs/local-webhooks.md`.

1. **Start the backend** from the branch you want to test. In PowerShell, from `E:\redline`:
   ```
   uv run --directory apps/backend --env-file ../../.env alembic upgrade head
   uv run --directory apps/backend --env-file ../../.env uvicorn redline.main:app --host 127.0.0.1 --port 8000
   ```
   Expected: `Application startup complete.`
2. **Start the tunnel** in a second terminal:
   ```
   npx --yes smee-client@5.0.0 -u https://smee.io/<your-channel> -t http://127.0.0.1:8000/webhook
   ```
   Expected: `Forwarding https://smee.io/... to http://127.0.0.1:8000/webhook` and `Connected`.
3. **Open a pull request on `redline-sandbox`.** In a third terminal, outside `E:\redline` (for example in `E:\`):
   ```
   git clone https://github.com/Shayan-Bhowmik/redline-sandbox.git
   cd redline-sandbox
   git switch -c e2e-demo
   Copy-Item -Recurse -Force E:\redline\sandbox\e2e\* .
   git add infra/network.tf app/Dockerfile yarn.lock
   git commit -m "e2e demo: insecure Terraform and Dockerfile"
   git push -u origin e2e-demo
   ```
   Then open a pull request from `e2e-demo` into `main` on GitHub. Push **one** commit only: the recorder needs exactly one Redline review on the head commit.
4. **Watch the backend log.** Expected, within a few seconds:
   ```
   webhook accepted for review ...
   review found 6 findings (6 new inline, 0 already commented, 0 for the summary, 0 fixed, 1 skipped files) ...
   review posted delivery=...
   job N review done
   ```
5. **Check the review on GitHub** (the PR's Files changed and Conversation tabs). It should show one review by `redline-gate-dev[bot]` with:
   - a summary that has a severity table, the rules triggered, and under "Skipped files (1)", `yarn.lock`: lockfile;
   - 6 inline comments:

   | File | Line | Rule |
   |---|---|---|
   | `infra/network.tf` | 3 | TF005 (provider without version) |
   | `infra/network.tf` | 16 | TF001 (SSH open to the internet) |
   | `infra/network.tf` | 25 | TF003 (public database) |
   | `app/Dockerfile` | 1 | DKR001 (runs as root) |
   | `app/Dockerfile` | 1 | DKR002 (`latest` tag) |
   | `app/Dockerfile` | 3 | DKR003 (`curl` piped into `sh`) |

   These six assume the sandbox has no `.redline.yml` on `main`. If it has one, its settings apply, and the summary's "Settings used" section shows them.
6. **Record the run.** Stop uvicorn first (Ctrl+C), so a stray event cannot post a second review. Then, from `E:\redline\apps\backend`:
   ```
   uv run --env-file ../../.env python scripts/record_e2e.py --pr <PR number>
   ```
   Expected: `saved Shayan-Bhowmik-redline-sandbox-pr<N>.json: 4 responses, 6 comments`. The 4 responses are the file list, `.redline.yml`, and the two analyzed files.
7. **Replay it offline:**
   ```
   uv run pytest tests/test_e2e.py -v
   ```
   Expected: 3 passed, including `test_recorded_run_replays_offline[Shayan-Bhowmik-redline-sandbox-pr<N>]`.
8. Commit the new fixture file with the rest of the change. CI runs the same replay with no GitHub access.

Leave the demo pull request open; it shows what Redline posts.

## Production run (P6-07)

The same pull request flow against the hosted stack: GitHub → Render (`https://redline-api-b9tc.onrender.com/webhook`) → Supabase job queue → worker → review by `redline-gate[bot]`, then the review in the dashboard at `https://redline-dashboard-alpha.vercel.app`.

1. Install the production app **Redline Gate** on `redline-sandbox` only (Only select repositories).
2. Wake the backend first: the free Render service sleeps after 15 minutes, and GitHub gives up on a delivery after 10 seconds without retrying. Until P6-08 adds automatic redelivery, a delivery that hit a sleeping service must be redelivered by hand (app settings → Advanced → Recent Deliveries → Redeliver).
3. Do not run the local backend and smee at the same time: the development app is also installed on the sandbox and would post a second review.
4. Open the pull request from a new branch with the files in `sandbox/e2e/`. Expected: the same six inline comments as above, by `redline-gate[bot]`.
5. Sign out of the dashboard and sign in again (installations are read at sign-in), then open Reviews.

## Dogfooding (P7-08)

The production app **Redline Gate** is installed on `redline-sandbox` and on `Redline` itself.

- `Redline` reviews its own pull requests. `.redline.yml` at the root skips `sandbox/`, `apps/backend/eval/corpus/` and `apps/backend/tests/`, which hold deliberately insecure samples and fake secrets. Redline reads that file from the base branch, so it had to be on `main` before the app was installed here.
- `redline-sandbox` gets the demo pull requests from `sandbox/demos/` (one per folder, never merged; see `sandbox/README.md` for the rules each should trigger).
- Done when at least five real pull requests carry reviews from `redline-gate[bot]`. Before P7-08: sandbox PRs #6 and #7. Result (2026-12-19): sandbox PRs #8 to #11 (the four demos) were reviewed too, six in total. On one line, a secret found by both a file rule (TF004, DKR004) and SEC004 is one comment, as designed (ADR-003).

