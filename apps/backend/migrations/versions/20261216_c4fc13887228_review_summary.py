"""review summary

Create Date: 2026-12-16 19:31:02.817577
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "c4fc13887228"
down_revision: str | Sequence[str] | None = "60e7dbce65ce"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("reviews", sa.Column("summary", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("reviews", "summary")
