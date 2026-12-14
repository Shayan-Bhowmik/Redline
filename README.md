# Redline

A private GitHub App that reviews infrastructure and pipeline changes in pull requests: Terraform, GitHub Actions workflows, Dockerfiles, hardcoded secrets and a few Python security patterns. It posts inline comments and a summary, and has a web dashboard for repositories, rules, review history and analytics.

Rule-based, no AI in the core. Runs at zero cost: FastAPI in Docker on Render (free), Supabase Postgres (free), and a static Next.js dashboard on Vercel (Hobby).

> Status: under construction.

## Repository layout

| Path | Contents |
|---|---|
| `apps/backend` | Python 3.12 FastAPI service (package `src/redline`): webhook, job queue, analyzers, API |
| `apps/dashboard` | Next.js static-export dashboard and landing page |
| `sandbox` | Deliberately insecure sample files for demos |
| `docs` | ADRs, security configuration, threat model, runbook, evaluation report |
| `.github/workflows` | CI/CD and scheduled workflows |

## Architecture

_Coming in P8-04._

## Local development

_Coming in P0-03 (backend) and P5-02 (dashboard)._ Copy `.env.example` to `.env` and fill in your own values; `.env` is never committed.

## License

[Apache License 2.0](LICENSE)
