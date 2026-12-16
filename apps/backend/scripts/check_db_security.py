"""Check the database's security setup (P6-03). Run from apps/backend after migrating:

  DATABASE_URL=<url> uv run python scripts/check_db_security.py

Connected as the owner (postgres): every table has row-level security, policies exist only for
redline_app, Supabase's Data API roles (anon, authenticated, service_role) hold no table
privileges, no role but the owner can execute a function in public, and redline_app holds row
privileges only.
Connected as redline_app: it reads every app table and cannot create a table, truncate, or read
alembic_version.
Changes nothing (rolled back) and prints only table and role names, never the URL. Exit 1 on
any problem.
"""

import sys

from sqlalchemy import Connection, text
from sqlalchemy.exc import DBAPIError

from redline.db import database_url, make_engine

APP_ROLE = "redline_app"
DATA_API_ROLES = ["anon", "authenticated", "service_role"]
ROWS = ("SELECT", "INSERT", "UPDATE", "DELETE")
NEVER = "TRUNCATE, REFERENCES, TRIGGER"  # has_table_privilege with a list: true if any is held


def tables(conn: Connection) -> list[str]:
    query = "SELECT tablename FROM pg_tables WHERE schemaname = 'public' ORDER BY tablename"
    return list(conn.scalars(text(query)))


def has(conn: Connection, role: str, table: str, privileges: str) -> bool:
    query = text("SELECT has_table_privilege(:role, :table, :privileges)")
    return bool(
        conn.scalar(query, {"role": role, "table": f'public."{table}"', "privileges": privileges})
    )


def owner_problems(conn: Connection) -> list[str]:
    flags = conn.execute(
        text(
            "SELECT rolsuper OR rolbypassrls OR rolcreaterole OR rolcreatedb"
            " FROM pg_roles WHERE rolname = :r"
        ),
        {"r": APP_ROLE},
    ).first()
    if flags is None:
        return [f"role {APP_ROLE} is missing: run the migrations"]
    problems = []
    if flags[0]:
        problems.append(f"{APP_ROLE} has superuser, BYPASSRLS, CREATEROLE or CREATEDB")
    if conn.scalar(text("SELECT has_schema_privilege(:r, 'public', 'CREATE')"), {"r": APP_ROLE}):
        problems.append(f"{APP_ROLE} can create objects in schema public")
    api_roles = list(
        conn.scalars(
            text("SELECT rolname FROM pg_roles WHERE rolname = ANY(:n)"), {"n": DATA_API_ROLES}
        )
    )
    for table in tables(conn):
        rls = conn.scalar(
            text("SELECT relrowsecurity FROM pg_class WHERE oid = :t ::regclass"),
            {"t": f'public."{table}"'},
        )
        if not rls:
            problems.append(f"{table}: row-level security is off")
        policy_roles = set(
            conn.scalars(
                text(
                    "SELECT unnest(roles) FROM pg_policies"
                    " WHERE schemaname = 'public' AND tablename = :t"
                ),
                {"t": table},
            )
        )
        expected = set() if table == "alembic_version" else {APP_ROLE}
        if policy_roles != expected:
            problems.append(
                f"{table}: policies for {sorted(policy_roles)}, expected {sorted(expected)}"
            )
        for role in api_roles:
            if has(conn, role, table, ", ".join(ROWS) + ", " + NEVER):
                problems.append(f"{table}: {role} has privileges")
        wanted = table != "alembic_version"
        if any(has(conn, APP_ROLE, table, p) != wanted for p in ROWS) or has(
            conn, APP_ROLE, table, NEVER
        ):
            problems.append(
                f"{table}: {APP_ROLE} privileges are not exactly {'rows' if wanted else 'none'}"
            )
    functions = list(
        conn.scalars(
            text(
                "SELECT p.oid::regprocedure::text FROM pg_proc p"
                " JOIN pg_namespace n ON n.oid = p.pronamespace WHERE n.nspname = 'public'"
            )
        )
    )
    for function in functions:  # "public" is the pseudo-role every role belongs to
        for role in ["public", *api_roles]:
            query = text("SELECT has_function_privilege(:r, CAST(:f AS regprocedure), 'EXECUTE')")
            if conn.scalar(query, {"r": role, "f": function}):
                problems.append(f"{function}: {role} can execute it")
    print(
        f"checked {len(tables(conn))} tables and {len(functions)} functions;"
        f" Data API roles present: {api_roles or 'none'}"
    )
    return problems


def denied(conn: Connection, sql: str) -> bool:
    try:
        with conn.begin_nested():
            conn.execute(text(sql))
    except DBAPIError:
        return True
    return False


def app_problems(conn: Connection) -> list[str]:
    app_tables = [t for t in tables(conn) if t != "alembic_version"]
    reads = {t: f'SELECT 1 FROM public."{t}" LIMIT 1' for t in app_tables}  # noqa: S608 - names from pg_tables
    problems = [f"{APP_ROLE} cannot read {t}" for t, sql in reads.items() if denied(conn, sql)]
    probes = {
        "create a table": "CREATE TABLE public.redline_probe (id int)",
        "truncate users": "TRUNCATE public.users",
        "read alembic_version": "SELECT 1 FROM public.alembic_version",
    }
    problems += [
        f"{APP_ROLE} can {label}" for label, sql in probes.items() if not denied(conn, sql)
    ]
    print(f"read {len(app_tables)} app tables as {APP_ROLE}")
    return problems


def main() -> int:
    engine = make_engine(database_url())
    with engine.connect() as conn:  # never committed: everything above rolls back
        user = conn.scalar(text("SELECT current_user"))
        print(f"connected as {user}")
        problems = app_problems(conn) if user == APP_ROLE else owner_problems(conn)
    engine.dispose()
    for problem in problems:
        print(f"PROBLEM: {problem}")
    print("OK" if not problems else f"{len(problems)} problem(s)")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
