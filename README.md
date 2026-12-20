# Redline

A private GitHub App that reviews infrastructure and pipeline changes in pull requests: Terraform, GitHub Actions workflows, Dockerfiles, hardcoded secrets and a few Python security patterns. It posts inline comments on the changed lines and a summary, and has a web dashboard for repositories, settings, review history and analytics.

Rule-based (25 rules, no AI), measured on a labeled corpus at **100% precision and 96% recall** ([evaluation report](docs/evaluation/report.md)). Runs at **zero cost**: FastAPI in Docker on Render (free), Supabase Postgres (free) and a static Next.js dashboard on Vercel (Hobby).

- Live dashboard: https://redline-dashboard-alpha.vercel.app
- Static demo, works even when the backend is asleep or down: https://redline-dashboard-alpha.vercel.app/demo/
- Example reviews: pull requests #8 to #11 in [redline-sandbox](https://github.com/Shayan-Bhowmik/redline-sandbox/pulls)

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

### Ground rules

1. **Never post a real secret.** Not in issues, examples, fixtures or screenshots. Use obviously fake values (`AKIAEXAMPLE...`, `hunter2-fake`). If you leaked one by mistake, rotate it first, then edit the post.
2. **Security problems in Redline itself are not public issues.** Use the repository's **Security** tab, then **Report a vulnerability**, so it can be fixed before it is disclosed.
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

## License

[Apache License 2.0](LICENSE)
