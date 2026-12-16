"""P6-03: the app role, row-level security, and Supabase's Data API roles locked out.

Postgres only (TEST_POSTGRES_URL). The fixture recreates Supabase's Data API roles and its
default grants on new tables in public, then migrates, so the tests see what Supabase sees.
"""
# ruff: noqa: S608 - table names come from pg_tables

import os
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest
from alembic import command
from conftest import TEST_POSTGRES_URL, AlembicConfig
from sqlalchemy import Engine, make_url
from sqlalchemy.exc import DBAPIError

from redline.db import make_engine

pytestmark = pytest.mark.skipif(not TEST_POSTGRES_URL, reason="needs TEST_POSTGRES_URL")

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_db_security.py"
API_ROLES = ("anon", "authenticated", "service_role")
BEFORE_RLS = "c4fc13887228"


@pytest.fixture
def supabase_like(database: str, alembic_config: AlembicConfig) -> Iterator[Engine]:
    engine = make_engine(database)
    with engine.begin() as conn:
        for role, extra in (("anon", ""), ("authenticated", ""), ("service_role", " BYPASSRLS")):
            conn.exec_driver_sql(
                f"DO $$ BEGIN IF NOT EXISTS (SELECT FROM pg_roles WHERE rolname = '{role}') "
                f"THEN CREATE ROLE {role} NOLOGIN{extra}; END IF; END $$"
            )
        conn.exec_driver_sql("GRANT USAGE ON SCHEMA public TO anon, authenticated, service_role")
        conn.exec_driver_sql(
            "ALTER DEFAULT PRIVILEGES IN SCHEMA public "
            "GRANT ALL ON TABLES TO anon, authenticated, service_role"
        )
        # Supabase's own helper: a SECURITY DEFINER function in public, executable by everyone.
        conn.exec_driver_sql(
            "CREATE FUNCTION public.rls_auto_enable() RETURNS integer LANGUAGE sql "
            "SECURITY DEFINER AS 'SELECT 1'"
        )
        # Explicit: an earlier test's migration may have changed the database-wide default.
        conn.exec_driver_sql("GRANT EXECUTE ON FUNCTION public.rls_auto_enable() TO PUBLIC")
    command.upgrade(alembic_config(database), BEFORE_RLS)
    yield engine
    engine.dispose()


def can(engine: Engine, role: str, sql: str) -> bool:
    with engine.connect() as conn:  # SET LOCAL ends with the transaction, rolled back on exit
        conn.exec_driver_sql(f"SET LOCAL ROLE {role}")
        try:
            conn.exec_driver_sql(sql)
        except DBAPIError:
            return False
    return True


def public_tables(engine: Engine) -> list[str]:
    with engine.connect() as conn:
        rows = conn.exec_driver_sql("SELECT tablename FROM pg_tables WHERE schemaname = 'public'")
        return sorted(row[0] for row in rows)


def run_check(url: str) -> subprocess.CompletedProcess[str]:
    env = {**os.environ, "DATABASE_URL": url}
    return subprocess.run(  # noqa: S603 - our own script with fixed arguments
        [sys.executable, str(SCRIPT)], capture_output=True, text=True, env=env, check=False
    )


def test_data_api_roles_cannot_read_any_table(
    supabase_like: Engine, alembic_config: AlembicConfig
) -> None:
    # Before this ticket's migrations, Supabase's default grants let the Data API in.
    assert can(supabase_like, "anon", "SELECT * FROM users")
    assert can(supabase_like, "anon", "SELECT public.rls_auto_enable()")

    command.upgrade(alembic_config(TEST_POSTGRES_URL), "head")
    tables = public_tables(supabase_like)
    assert len(tables) == 12  # 11 app tables + alembic_version
    for role in API_ROLES:  # service_role bypasses RLS, so the revoked grants are what stop it
        for table in tables:
            assert not can(supabase_like, role, f'SELECT * FROM public."{table}"'), (role, table)
            assert not can(supabase_like, role, f'DELETE FROM public."{table}"'), (role, table)
        assert not can(supabase_like, role, "SELECT public.rls_auto_enable()"), role
    with supabase_like.begin() as conn:  # a function created after the migrations
        conn.exec_driver_sql(
            "CREATE FUNCTION public.later() RETURNS integer LANGUAGE sql AS 'SELECT 1'"
        )
    for role in (*API_ROLES, "redline_app"):
        assert not can(supabase_like, role, "SELECT public.later()"), role


def test_app_role_reads_and_writes_rows_only(
    supabase_like: Engine, alembic_config: AlembicConfig
) -> None:
    command.upgrade(alembic_config(TEST_POSTGRES_URL), "head")
    for table in public_tables(supabase_like):
        allowed = table != "alembic_version"
        assert can(supabase_like, "redline_app", f'SELECT * FROM public."{table}"') == allowed
    assert can(
        supabase_like,
        "redline_app",
        "INSERT INTO users (github_id, login, created_at) VALUES (1, 'x', now())",
    )
    assert not can(supabase_like, "redline_app", "CREATE TABLE public.probe (id int)")
    assert not can(supabase_like, "redline_app", "TRUNCATE users")
    assert not can(supabase_like, "redline_app", "ALTER TABLE users DISABLE ROW LEVEL SECURITY")


def test_check_script_passes_as_owner_and_app_and_catches_a_gap(
    supabase_like: Engine, alembic_config: AlembicConfig
) -> None:
    command.upgrade(alembic_config(TEST_POSTGRES_URL), "head")
    owner = run_check(TEST_POSTGRES_URL)
    assert owner.returncode == 0, owner.stdout + owner.stderr
    assert "Data API roles present: ['anon', 'authenticated', 'service_role']" in owner.stdout

    with supabase_like.begin() as conn:
        conn.exec_driver_sql("ALTER ROLE redline_app LOGIN PASSWORD 'local-test-only'")
    app_url = make_url(TEST_POSTGRES_URL).set(username="redline_app", password="local-test-only")
    try:
        app = run_check(app_url.render_as_string(hide_password=False))
        assert app.returncode == 0, app.stdout + app.stderr
        assert "connected as redline_app" in app.stdout
        assert "local-test-only" not in app.stdout + app.stderr
    finally:
        with supabase_like.begin() as conn:
            conn.exec_driver_sql("ALTER ROLE redline_app NOLOGIN PASSWORD NULL")

    # A table left open, as a later migration that forgets RLS would leave it.
    with supabase_like.begin() as conn:
        conn.exec_driver_sql("ALTER TABLE jobs DISABLE ROW LEVEL SECURITY")
        conn.exec_driver_sql("GRANT SELECT ON jobs TO anon")
    gap = run_check(TEST_POSTGRES_URL)
    assert gap.returncode == 1
    assert "jobs: row-level security is off" in gap.stdout
    assert "jobs: anon has privileges" in gap.stdout

    with supabase_like.begin() as conn:  # a function left callable by every role
        conn.exec_driver_sql("GRANT EXECUTE ON FUNCTION public.rls_auto_enable() TO PUBLIC")
    assert "rls_auto_enable(): public can execute it" in run_check(TEST_POSTGRES_URL).stdout
