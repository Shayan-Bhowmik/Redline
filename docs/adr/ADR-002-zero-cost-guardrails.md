# ADR-002: Zero-cost guardrails

- **Status:** Accepted
- **Date:** 2026-12-14

## Context

Redline must cost nothing to build and run. Free plans can change, and some providers bill automatically once a payment method is on file. The owner is a student with no budget for surprises.

## Decision

1. **No payment method on any account** (Render, Supabase, Vercel, GitHub). If a signup or feature asks for a card, stop and decide with the owner before going further.
2. **Free plans only:** Render free web service, Supabase free plan, Vercel Hobby, GitHub Free with a public repository. No paid add-ons, upgrades, custom domains or paid third-party services.
3. **Public repository**, so GitHub Actions minutes, rulesets, code scanning and GHCR images are covered by GitHub's free terms for public repositories (re-checked in P7-03 and P7-06).
4. **Re-read provider terms at the ticket that uses them** (P6-03 Supabase, P6-04 Render, P6-06 Vercel, P7-03 GHCR) and record what was found and where in `docs/PROGRESS.md`.
5. **Design for free-tier limits instead of paying to remove them:** cold-start redelivery, keep-alive, retention cleanup, review caps (see ADR-001 consequences).
6. **Optional AI providers** (stretch only) must use free tiers, be off by default and never be called in CI.

## Consequences

- With no card on file, exceeding a limit suspends or pauses a service instead of billing. That is an accepted risk; the runbook covers recovery, and a recorded demo and static fallback page keep the project demonstrable if hosting is lost.
- Some conveniences are unavailable (always-on backend, automatic database backups, custom domain). These are documented as limitations, not worked around with paid plans.
- Any ticket step that could cost money is flagged in its report before the owner acts.
