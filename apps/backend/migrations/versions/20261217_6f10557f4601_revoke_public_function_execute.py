"""revoke EXECUTE on functions in public from PUBLIC (P6-03)

Postgres grants EXECUTE on every new function to PUBLIC (all roles), so revoking it from
anon and authenticated alone (9de7d7204723) left Supabase's own SECURITY DEFINER helper
public.rls_auto_enable() callable by them (Security Advisor warnings). Postgres only.

Create Date: 2026-12-17 10:00:00
"""

from collections.abc import Sequence

from alembic import op

revision: str = "6f10557f4601"
down_revision: str | Sequence[str] | None = "9de7d7204723"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    op.execute("REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA public FROM PUBLIC")
    # The PUBLIC default is global, so it can only be revoked globally (not IN SCHEMA): this
    # covers functions the migrating role creates later, in any schema.
    op.execute("ALTER DEFAULT PRIVILEGES REVOKE EXECUTE ON FUNCTIONS FROM PUBLIC")


def downgrade() -> None:
    # Nothing to undo: re-granting EXECUTE to every role would reopen the functions.
    pass
