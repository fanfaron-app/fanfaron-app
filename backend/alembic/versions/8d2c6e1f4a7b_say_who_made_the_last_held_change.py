"""say who made the last held change

Revision ID: 8d2c6e1f4a7b
Revises: 3bfca496f4d3
Create Date: 2026-12-15 12:00:00.000000

A held notification keeps what its last change says of itself, such as
whether a member changed their own role or the board did.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "8d2c6e1f4a7b"
down_revision: str | None = "3bfca496f4d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the detail of the last change."""
    with op.batch_alter_table("pending_notification") as batch_op:
        batch_op.add_column(sa.Column("detail", sa.JSON(), nullable=True))


def downgrade() -> None:
    """Drop the detail of the last change."""
    with op.batch_alter_table("pending_notification") as batch_op:
        batch_op.drop_column("detail")
