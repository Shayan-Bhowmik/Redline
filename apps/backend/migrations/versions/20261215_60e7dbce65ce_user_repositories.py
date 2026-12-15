"""user repositories

Create Date: 2026-12-15 20:40:21.842851
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "60e7dbce65ce"
down_revision: str | Sequence[str] | None = "e80de1b8b902"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "user_repositories",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("repository_id", sa.Integer(), nullable=False),
        sa.Column("can_admin", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["repository_id"],
            ["repositories.id"],
            name=op.f("fk_user_repositories_repository_id_repositories"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_user_repositories_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "repository_id", name=op.f("pk_user_repositories")),
    )
    op.create_index(
        op.f("ix_user_repositories_repository_id"), "user_repositories", ["repository_id"]
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_user_repositories_repository_id"), table_name="user_repositories")

    op.drop_table("user_repositories")
