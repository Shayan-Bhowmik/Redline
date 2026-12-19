# ADR-007: Deploy pipeline: approval gate, Git builds and signed images

- **Status:** Accepted
- **Date:** 2026-12-19 (records owner decisions in P7-04, P7-05, P7-10 and P7-11)

## Context

The PRD asks for approval-gated production deploys, a published and scanned image, and a rollback path, all on free plans. Render can deploy a public GHCR image only on an image-backed service; the existing service builds from the Git repository. Render's free tier has no pre-deploy command, so migrations cannot run automatically.

## Decision

1. **Render builds the approved commit from Git** (deploy hook with `ref=<sha>`), not the GHCR image (owner, 2026-12-18). The CI job then waits until `/health` reports that commit.
2. **Approval:** the backend and dashboard deploy jobs run in the GitHub environment `prod_env` (owner as required reviewer, `main` only), which alone holds the deploy hook and the Vercel token. Vercel's own builds of `main` are off; Vercel deploys the dashboard that CI built.
3. **The image is still built, scanned, published to GHCR and signed** keylessly with cosign; every deploy and rollback verifies that the commit's image was signed by `ci.yml` on `main` before calling Render (owner, 2026-12-19). This proves the commit passed CI; it does not prove Render's build is the same bytes.
4. **Rollback** is a manual workflow that redeploys an earlier signed commit through the same script and concurrency group.
5. **Migrations** are applied by the owner before deploying code that needs them, and are never undone.
6. **No staging environment** (P7-11 skipped, owner 2026-12-19): a second Render service would share the 750 free hours with production, and a second Supabase project would use the last free slot. Pull request checks and Vercel previews cover the need.

## Consequences

- Production never changes without the owner's click, and each deploy is a recorded workflow run.
- Commits published before P7-10 are unsigned and cannot be deployed or rolled back to.
- A deploy that needs a new migration is two steps (migrate, then approve); forgetting the first fails the new code's health check, and Render keeps the old version.
- Switching Render to the image would make the signature cover what runs, at the cost of a new service and URL.
- Steps: [deploy.md](../deploy.md) and [runbook.md](../runbook.md).
