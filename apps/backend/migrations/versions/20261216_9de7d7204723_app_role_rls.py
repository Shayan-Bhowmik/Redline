"""least-privilege app role and row-level security (P6-03)

Postgres only; SQLite has neither. Run as the database owner (`postgres` on Supabase). The app
role is created without a password, so no secret lives here: the owner sets one in Supabase
(docs/security-config.md). A new table in a later migration needs the same three things (grant,
RLS, policy); tests/test_db_security.py fails until it has them.

Create Date: 2026-12-16 20:10:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "9de7d7204723"
down_revision: str | Sequence[str] | None = "c4fc13887228"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Loops run on the server (DO blocks), so the offline SQL render works too. `anon`,
# `authenticated` and `service_role` are Supabase's Data API roles; a plain Postgres has none.
UPGRADE = """
DO $$
DECLARE
    t text;
    api text;
    kind text;
BEGIN
    IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'redline_app') THEN
        CREATE ROLE redline_app NOLOGIN;
    END IF;
    -- Rows only: no DDL, no TRUNCATE, nothing on alembic_version.
    GRANT USAGE ON SCHEMA public TO redline_app;
    GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO redline_app;
    GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO redline_app;
    REVOKE ALL ON public.alembic_version FROM redline_app;
    FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
        EXECUTE format('ALTER TABLE public.%I ENABLE ROW LEVEL SECURITY', t);
        IF t <> 'alembic_version' THEN
            -- Tenant isolation stays in the API's queries; RLS locks out every other role.
            EXECUTE format('CREATE POLICY redline_app_all ON public.%I FOR ALL TO redline_app '
                           'USING (true) WITH CHECK (true)', t);
        END IF;
    END LOOP;
    FOR api IN SELECT rolname FROM pg_roles
               WHERE rolname IN ('anon', 'authenticated', 'service_role') LOOP
        FOREACH kind IN ARRAY ARRAY['TABLES', 'SEQUENCES', 'FUNCTIONS'] LOOP
            EXECUTE format('REVOKE ALL ON ALL %s IN SCHEMA public FROM %I', kind, api);
            -- Supabase grants new objects in public to these roles by default; stop that too.
            EXECUTE format('ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON %s FROM %I',
                           kind, api);
        END LOOP;
    END LOOP;
END $$
"""

# The Data API roles stay revoked: a downgrade must not reopen the tables.
DOWNGRADE = """
DO $$
DECLARE
    t text;
BEGIN
    FOR t IN SELECT tablename FROM pg_tables WHERE schemaname = 'public' LOOP
        EXECUTE format('DROP POLICY IF EXISTS redline_app_all ON public.%I', t);
        EXECUTE format('ALTER TABLE public.%I DISABLE ROW LEVEL SECURITY', t);
    END LOOP;
    IF EXISTS (SELECT FROM pg_roles WHERE rolname = 'redline_app') THEN
        REVOKE ALL ON ALL TABLES IN SCHEMA public FROM redline_app;
        REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM redline_app;
        REVOKE ALL ON SCHEMA public FROM redline_app;
        DROP ROLE redline_app;
    END IF;
END $$
"""


def upgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute(UPGRADE)


def downgrade() -> None:
    if op.get_context().dialect.name == "postgresql":
        op.execute(DOWNGRADE)
