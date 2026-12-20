# Redline

A private GitHub App that reviews infrastructure and pipeline changes in pull requests: Terraform, GitHub Actions workflows, Dockerfiles, hardcoded secrets and a few Python security patterns. It posts inline comments on the changed lines and a summary, and has a web dashboard for repositories, settings, review history and analytics.

Rule-based (25 rules, no AI), measured on a labeled corpus at **100% precision and 96% recall** ([evaluation report](docs/evaluation/report.md)). Runs at **zero cost**: FastAPI in Docker on Render (free), Supabase Postgres (free) and a static Next.js dashboard on Vercel (Hobby).

- Live dashboard: https://redline-dashboard-alpha.vercel.app
- Static demo, works even when the backend is asleep or down: https://redline-dashboard-alpha.vercel.app/demo/
- Example reviews: pull requests #8 to #11 in [redline-sandbox](https://github.com/Shayan-Bhowmik/redline-sandbox/pulls)

## Can I install Redline on my repositories?

**No.** The hosted Redline cannot be installed on your account or organization, and there is no public install link. This is on purpose:

1. **It is a private GitHub App.** GitHub lets a private app be installed only on the account that registered it. Redline's app is registered as private and installed on its owner's repositories only ([security configuration](docs/security-config.md)).
2. **It runs on free hosting meant for personal use.** Render's free web service and Vercel Hobby are for personal, non-commercial projects. Serving other people's repositories from them would go against those plans.
3. **It is not built to hold other people's data.** Supabase Free has no backups, and an idle free project can be paused. A lost database would mean lost review history with no way to restore it.
4. **It is sized for one person.** One instance, one review at a time, a cold start of about a minute after 15 idle minutes, and at most 30 reviews per repository per day.
5. **It is a student project with no support or guarantee.** Nobody is on call, and the hosted service can be slow, down or shut down at any time (see [Terms](#terms)).

**What you can do instead:**

- **Try it without installing anything:** open the [static demo](https://redline-dashboard-alpha.vercel.app/demo/) and the example reviews in [redline-sandbox](https://github.com/Shayan-Bhowmik/redline-sandbox/pulls).
- **Run the rules on your own files**, locally, with no accounts: see [Try Redline on one file](#try-redline-on-one-file).
- **Run your own copy** for your own repositories. The code is Apache-2.0, so you can register your own GitHub App and host it yourself:
  - locally, with the one-command stack ([Local stack with Postgres](#local-stack-with-postgres-one-command)) and webhooks forwarded to your machine ([docs/local-webhooks.md](docs/local-webhooks.md));
  - or hosted on the same free plans, following [docs/redeploy.md](docs/redeploy.md) step by step (about 2 hours).

  Your copy is yours: it only sees the repositories you install your app on, and these terms and this privacy notice do not cover it. You are responsible for it and for the provider terms it runs under.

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

## Contributing

Ideas, bug reports and new rules are welcome. **Please read this whole section before you open an issue or a pull request.** Issues that skip the required details below are closed with a link back here.

> **You do not need the Redline app installed to contribute, and you cannot install it** ([why](#can-i-install-redline-on-my-repositories)). Everything a rule needs is tested on your own machine, with no GitHub App, accounts or secrets:
>
> - run any rule on any file with [Try Redline on one file](#try-redline-on-one-file);
> - run the full test suite with `uv run pytest` (GitHub is mocked; the end-to-end test replays a recorded real pull request, so comment posting is tested too);
> - score every rule on the labeled corpus with `uv run python scripts/evaluate.py --no-save`.
>
> These are the same checks CI runs on your pull request. To see live comments on your own pull requests, [run your own copy](#can-i-install-redline-on-my-repositories).

### Ground rules

1. **Never post a real secret.** Not in issues, examples, fixtures or screenshots. Use obviously fake values (`AKIAEXAMPLE...`, `hunter2-fake`). If you leaked one by mistake, rotate it first, then edit the post.
2. **Security problems in Redline itself are not public issues.** Use the repository's **Security** tab, then **Report a vulnerability**, so it can be fixed before it is disclosed. What to include and what to expect is in [SECURITY.md](SECURITY.md).
3. **One issue or pull request per topic.** One rule, one bug, one false positive.
4. **Search first.** Check open and closed issues and the [rule table](docs/adr/ADR-003-rule-catalog.md#final-rule-table-25-rules) so you do not report something that already exists or was declined.
5. **Test before you post.** A rule idea or bug report needs a snippet you actually ran through Redline (see [Try Redline on one file](#try-redline-on-one-file)) and the output you got.
6. **Be specific and kind.** Show the line, the output and what you expected. Opinions without an example cannot be acted on.

### Where the rulebook lives

| File | Role |
|---|---|
| [docs/adr/ADR-003-rule-catalog.md](docs/adr/ADR-003-rule-catalog.md) | **The rulebook, the source of truth.** Every rule's ID, severity, file type, what it detects and why, plus the severity model. |
| [docs/analyzers.md](docs/analyzers.md) | How each rule decides, on which line it reports, what it skips on purpose, and the analyzer contract. |
| `apps/backend/src/redline/rules.py` | The same catalog in code. `test_catalog_matches_adr_003` fails if it and ADR-003 disagree. |
| `apps/backend/src/redline/analyzers/` | One analyzer per file type: `secrets.py` (any file), `workflows.py`, `terraform.py`, `dockerfile.py`, `python.py`. |
| `apps/backend/eval/corpus/` | The labeled corpus behind the precision and recall numbers ([its README](apps/backend/eval/corpus/README.md)). |

### What makes a good rule

A new rule is accepted only if it meets all of these:

- **A real, known risk.** It catches a mistake that leads to exposure, privilege, leaked credentials or code execution, and you can link a source (provider docs, an advisory, a CIS or OWASP item, a public incident). Style preferences are not rules.
- **Precise.** It almost never fires on safe code. Redline is at 100% precision on its corpus; a rule that adds noise will not be merged. When unsure, report less.
- **Decidable from one file.** Redline reads the changed file only. It does not follow variables across files, call cloud APIs or know runtime values (`var.x` is unknown, so it is not reported).
- **Never runs the code.** Detection parses (`ast`, `yaml.safe_load`, the HCL parser) or matches text. No network, no `eval`, no subprocess.
- **Fits a supported file type:** any text file, GitHub Actions workflows, Terraform, Dockerfiles or Python. Other file types need an issue first to agree on scope.
- **Fixable.** The comment says what is wrong and how to fix it, in one or two sentences, and never prints a full secret.
- **Has one fixed severity** from the [severity model](docs/adr/ADR-003-rule-catalog.md#severity-model): critical, high, medium, low or info.

### Try Redline on one file

Needs Git, [uv](https://docs.astral.sh/uv/) and the [Quick start](#quick-start-run-the-tests-about-10-minutes) setup. No accounts or secrets. From `apps/backend`, run every rule on a file, giving the path Redline should see (it decides the file type, for example `.github/workflows/ci.yml`, `infra/main.tf`, `Dockerfile`, `app.py`):

```bash
uv run python - path/to/your/file Dockerfile <<'EOF'
import sys
from redline.analysis import SourceFile
from redline.config import ActiveConfig, RepoConfig
from redline.review import registry_for

file, repo_path = sys.argv[1], sys.argv[2]  # the file to check, and the path Redline should see
config = ActiveConfig(RepoConfig(), "defaults")
content = open(file, encoding="utf-8").read()
for f in registry_for(config).run(SourceFile(repo_path, None, content), config.config.rule_settings()):
    print(f"{f.rule_id} line {f.line} [{f.severity}] {f.message}")
EOF
```

It prints one line per finding, for example ``DKR002 line 1 [low] Base image `python:latest` uses `:latest`.`` Nothing printed means no rule fired. Paste this output into your issue.

### Opening an issue

Pick the type that fits and include **every** item listed for it. Put code in fenced code blocks.

**1. New rule proposal**

- **Title:** `Rule proposal: <file type>: <what it catches>`, for example `Rule proposal: Terraform: EKS cluster endpoint open to the internet`.
- **The risk:** what can go wrong, in two or three sentences, with a link to a source.
- **Bad example:** the smallest file that should be flagged, with the exact line marked.
- **Good example:** the fixed version, which must stay clean, plus one safe look-alike that must **not** be flagged (this is how precision is protected).
- **Proof you tested it:** the [one-file check](#try-redline-on-one-file) output for both examples, showing no current rule already catches it.
- **Proposed severity** and why, using the severity model.
- **Suggested comment text:** the message and the fix Redline should post.
- **Known false-positive risks:** cases where the pattern looks unsafe but is fine.
- **Will you build it?** Say so if you plan to open the pull request yourself.

**2. False positive or missed finding**

- **Title:** `False positive: <rule ID>` or `Missed finding: <rule ID or file type>`.
- **Steps to reproduce:** the minimal file (fake values only), the path you gave it, and the exact command you ran.
- **Expected result:** which rule should or should not fire, on which line.
- **Actual result:** the output you got, pasted as text.
- **Why you think it is wrong:** a link or a short reason.
- **Redline version:** the commit SHA (`git rev-parse --short HEAD`) or the release.
- **Your `.redline.yml`**, if the repository has one.

**3. Bug in the app, dashboard or setup**

- **Title:** a short description of what broke.
- **Steps to reproduce:** numbered, starting from a clean checkout or a named page.
- **Expected result** and **actual result**.
- **Logs or screenshots** with secrets, tokens and private repository names removed.
- **Environment:** OS, Python and Node versions, browser for dashboard issues, and the commit SHA.
- **What you already tried.**

### Building a rule, step by step

Open a rule proposal issue first and wait for agreement on the scope and severity before you write code. Then:

1. **Set up:** fork the repository, clone your fork and run the [Quick start](#quick-start-run-the-tests-about-10-minutes). All tests must pass before you change anything.
2. **Branch:** `git checkout -b rule/<new-id>-<short-name>`.
3. **Pick the ID:** the next free number in the prefix for the file type: `SEC` (any file), `GHA` (workflows), `TF` (Terraform), `DKR` (Dockerfiles), `PY` (Python). IDs are never reused.
4. **Write the rule into the rulebook:** add a row to the rule table in [ADR-003](docs/adr/ADR-003-rule-catalog.md) with ID, severity, file type, what it detects and the rationale, and update the counts under the table.
5. **Add it to the code catalog:** the same ID, severity, file type and a short title in `RULES` in `apps/backend/src/redline/rules.py`. Run `uv run pytest tests/test_analysis.py`; `test_catalog_matches_adr_003` passes only when both agree.
6. **Implement the check** in the analyzer for that file type under `apps/backend/src/redline/analyzers/`, and add the ID to the analyzer's `rules` set. Follow the [analyzer contract](docs/analyzers.md#rules-for-analyzers): build findings with `Finding.of(...)`, report on the line of the problem, redact secrets, handle invalid input by returning no findings, and never execute anything.
7. **Write the tests** in the analyzer's test file under `apps/backend/tests/` (`test_workflows.py`, `test_terraform.py`, `test_dockerfile.py`, `test_python_rules.py`, `test_secrets.py`), following the style already in that file:
   - a **bad fixture** where every line that must be reported carries an `# expect <ID>` marker; the test requires exactly those lines, no more, no fewer;
   - a **good fixture** with the safe version and the safe look-alikes, which must report nothing;
   - edge cases: Windows line endings, comments, empty and invalid files;
   - if the rule can show a secret, a test that the message is redacted.
8. **Add labeled examples to the corpus:** put a realistic file under `apps/backend/eval/corpus/own/<type>/` and an entry in `labels.yml` with its path, the `as` path and the `expect: [ID@line]` labels, written from the rule's definition, not from Redline's output. Use `{{fake:...}}` markers instead of key-shaped values.
9. **Measure:** run `uv run python scripts/evaluate.py --no-save`. The new rule should show high precision, and **no existing rule's numbers may drop**. Then run it without `--no-save` to update `docs/evaluation/rule-precision.md`.
10. **Document it:** add the rule to its file type's table in [docs/analyzers.md](docs/analyzers.md) (where it reports, what it detects, what it skips on purpose), and update the rule count in this README if it changes.
11. **Refresh the static demo** if a message changed or a demo file is affected: `uv run python scripts/export_demo.py` (CI fails while it is stale).
12. **Run every check CI runs**, from `apps/backend`; all must pass:

    ```bash
    uv run ruff check
    uv run ruff format --check
    uv run mypy
    uv run pytest
    uv run python scripts/evaluate.py --no-save
    ```

13. **Open the pull request** against `main`, linking the issue (`Closes #<number>`).

### Pull request checklist

Copy this into the pull request description and tick every box:

- [ ] Linked to an agreed issue
- [ ] ADR-003 row, `rules.py` entry and `docs/analyzers.md` row added
- [ ] Bad fixture with `# expect` markers, good fixture and edge-case tests
- [ ] Corpus file and labels added; evaluation run, no existing rule got worse
- [ ] `ruff check`, `ruff format --check`, `mypy` and `pytest` pass locally
- [ ] No real secrets anywhere; secret values in messages are redacted
- [ ] One rule or one fix per pull request, with a clear title (`feat: TF007 EKS public endpoint`)

Every pull request runs the full CI (lint, types, tests, image scan, CodeQL, secret scan) and needs a review before it is merged. Small, focused pull requests are reviewed fastest.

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

## Terms

*Last updated December 16, 2026. The same terms are on the [dashboard](https://redline-dashboard-alpha.vercel.app/terms/).*

Redline is a private student project, not a commercial service. By installing the GitHub App or signing in to the dashboard, you agree to these terms.

- **Who can use it.** Redline is built for its owner's own repositories. It is not offered to the public, and access can be removed at any time.
- **No guarantee.** Redline is provided as is, without warranty of any kind. Its rules can miss problems and can flag code that is fine. A clean review does not mean a change is safe; keep your own review and testing. The service runs on free hosting and may be slow to wake, unavailable, or shut down without notice.
- **Your responsibilities.** Install the GitHub App only on repositories you are allowed to share with it. Do not try to break, overload or get around the service's security.
- **Data.** What Redline stores and for how long is described under [Privacy](#privacy).
- **Source code.** The source code is published under the [Apache License 2.0](LICENSE). That license covers the code; these terms cover using the hosted service. A copy you run yourself is not covered by these terms.
- **Changes and contact.** These terms may change; the date above shows the latest version. Questions: [open an issue](https://github.com/Shayan-Bhowmik/Redline/issues).

## Privacy

*Last updated December 16, 2026. The same notice is on the [dashboard](https://redline-dashboard-alpha.vercel.app/privacy/).*

Only the owner and people the owner installs Redline for use the hosted service. There is no advertising, no tracking and no visitor analytics.

**What Redline stores**

- **Your GitHub account:** your GitHub user ID, login name and avatar address, saved when you sign in, and which repositories GitHub says you can see.
- **Repositories and settings:** the account and repository names where the GitHub App is installed, and the review settings chosen for each.
- **Reviews:** for each reviewed pull request, its number, commit, status, the summary Redline posted, and each finding (file, line, rule, severity, message and suggested fix). Values that look like secrets are masked before anything is stored or logged.
- **Webhook and job records:** the ID of each event GitHub sends, so the same event is not reviewed twice, and a queue entry per review naming the repository, pull request number and commit.

Redline does not store your code. The lines shown around a finding are read from GitHub when you open a review and are not saved. Redline never runs the code it reviews.

**How long it is kept**

- Reviews and their findings: deleted after 90 days.
- Webhook records: deleted after 7 days.
- Your account, repository settings and queue entries: until the owner deletes them or the project is shut down.

**Cookies and sign-in**

Signing in sets one cookie on the Redline API, `redline_oauth`. It holds a one-time check value between leaving for GitHub and coming back, and it expires within 10 minutes. It is needed to sign in safely, so there is no cookie banner. After sign-in, your session is a token kept in the page's memory for at most one hour; closing or reloading the page ends it. While you sign in, the browser's session storage also holds the dashboard page you were heading to, and it is cleared when you arrive. The site sets no other cookies and uses no analytics.

**Who processes the data**

- GitHub: sign-in and the pull requests Redline reviews.
- Render: runs the Redline API.
- Supabase: hosts the database.
- Vercel: hosts the website.

These providers may keep their own logs, such as IP addresses, under their own privacy policies.

**Your choices**

You can uninstall the GitHub App or revoke its access in your GitHub settings at any time. To ask what is stored about you, or to have it deleted, [open an issue](https://github.com/Shayan-Bhowmik/Redline/issues). Do not put private information in the issue itself.

## License

[Apache License 2.0](LICENSE)
