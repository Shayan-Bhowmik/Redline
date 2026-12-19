# ADR-006: Database access on Supabase

- **Status:** Accepted
- **Date:** 2026-12-19 (records decisions made in P6-03)

## Context

Supabase gives every project a public REST API (the Data API) and API keys that reach the database through it, including a `service_role` that bypasses row-level security. Redline needs none of that: only its own API talks to the database. The free plan reaches the database directly only over IPv6, which Render's docs do not promise.

## Decision

1. **The API connects as `redline_app`**, a role created by a migration without a password: rows only (select, insert, update, delete), no DDL, no TRUNCATE, no BYPASSRLS, no access to `alembic_version`. Migrations run as `postgres`, by the owner only.
2. **Row-level security on every table**, with one policy per table for `redline_app` only. Tenant isolation stays in the API's queries (every dashboard query joins through the user's repositories); RLS is the wall around the database, not the per-user filter.
3. **The Data API is closed three ways:** turned off in Supabase; every privilege revoked from `anon`, `authenticated` and `service_role` (also for future objects and functions); no policy for those roles. The anon and service-role keys are not used or stored anywhere.
4. **Connection:** Supavisor session pooler (IPv4, port 5432) with `sslmode=require`; at most 10 pooled connections, checked before use.
5. **Checks:** `tests/test_db_security.py` runs against Postgres in CI, and `scripts/check_db_security.py` against Supabase; both fail for a table without RLS, policy and grants.

## Consequences

- A leaked Supabase project URL or anon key exposes nothing; a bug in the API cannot change the schema.
- Every new table needs the grant, RLS and policy in its migration, or the checks fail.
- The server certificate is not verified (`verify-full` would need Supabase's CA in the image): an accepted risk in the [threat model](../threat-model.md).
- Details and sources: [security-config.md](../security-config.md#database-supabase-p6-03).
