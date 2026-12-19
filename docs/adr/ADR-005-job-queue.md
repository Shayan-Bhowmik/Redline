# ADR-005: Postgres job queue and a single process

- **Status:** Accepted
- **Date:** 2026-12-19 (records decisions made in P1-05, P1-09 and P6-01)

## Context

GitHub waits 10 seconds for a webhook answer and never retries a failed delivery by itself. A review takes longer: it fetches files, runs the analyzers and posts comments. Work must survive restarts, because Render's free service restarts and sleeps at any time. Redis, a separate worker service and a hosted queue would each be another account, another free tier to watch, or a cost (ADR-002).

## Decision

1. **The queue is a `jobs` table in the same Postgres.** The webhook stores the delivery and its job in **one transaction** and answers 202; a replayed delivery ID creates neither again.
2. **The worker is a thread inside the API process.** It claims the oldest due job with `SELECT ... FOR UPDATE SKIP LOCKED` plus a guarded update, so a second worker (if ever added) cannot take the same job.
3. **Retries:** at most 5 attempts with exponential backoff (30 s, 1, 2, 4 min); then the job is marked `dead` and logged with its delivery ID. A job left `running` for 10 minutes (the process died) goes back to `pending` on the worker's next loop.
4. **One process:** the image starts uvicorn with `--workers 1`, because the worker thread and the in-memory rate limiter assume a single instance.
5. **Missed deliveries** are redelivered from GitHub's delivery log on startup and every 5 minutes (P6-08), so the queue does not depend on the service being awake.

## Consequences

- No extra service or account; the queue is as durable as the database and is covered by the same backups (none on Supabase Free, ADR-002).
- Reviews wait while Render sleeps, then run; nothing is lost.
- Throughput is one review at a time, plenty for a private app with at most 30 reviews per repository per day.
- Scaling out would need a shared rate limiter and more than one worker; the claim query already allows several workers.
- Dead jobs need a person: see [runbook.md](../runbook.md#dead-jobs).
