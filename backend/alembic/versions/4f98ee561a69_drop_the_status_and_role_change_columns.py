"""drop the status and role change columns

Revision ID: 4f98ee561a69
Revises: 8d2c6e1f4a7b
Create Date: 2026-12-19 12:00:00.000000

The held notifications replaced these columns. The models stopped declaring
them a release ago, so no backend still running reads them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "4f98ee561a69"
down_revision: str | None = "8d2c6e1f4a7b"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The type stays: musician.role uses it. On SQLite it is a VARCHAR.
musician_role = postgresql.ENUM(
    "MEMBER", "BOARD", "GUEST", name="musicianrole", create_type=False
)


def upgrade() -> None:
    """Drop the columns."""
    with op.batch_alter_table("musician") as batch_op:
        batch_op.drop_column("role_change_id")
        batch_op.drop_column("role_before_change")

    with op.batch_alter_table("event") as batch_op:
        batch_op.drop_column("status_change_id")
        batch_op.drop_column("status_before_change")


def downgrade() -> None:
    """Add the columns back, empty."""
    with op.batch_alter_table("event") as batch_op:
        batch_op.add_column(
            sa.Column("status_before_change", sa.String(), nullable=True)
        )
        batch_op.add_column(sa.Column("status_change_id", sa.Uuid(), nullable=True))

    with op.batch_alter_table("musician") as batch_op:
        batch_op.add_column(
            sa.Column("role_before_change", musician_role, nullable=True)
        )
        batch_op.add_column(sa.Column("role_change_id", sa.Uuid(), nullable=True))
