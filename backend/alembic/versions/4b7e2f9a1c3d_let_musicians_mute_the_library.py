"""let musicians mute the notifications about the library

Revision ID: 4b7e2f9a1c3d
Revises: 2154044759bc
Create Date: 2026-12-14 22:00:00.000000

Musicians hear about new pieces, new setlists and the archives, unless they
turn it off. It is on for everyone at first.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4b7e2f9a1c3d"
down_revision: str | Sequence[str] | None = "2154044759bc"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the library toggle, on for every musician."""
    with op.batch_alter_table("notificationpreference") as batch_op:
        batch_op.add_column(
            sa.Column("pieces", sa.Boolean(), server_default=sa.true(), nullable=False)
        )


def downgrade() -> None:
    """Drop the library toggle."""
    with op.batch_alter_table("notificationpreference") as batch_op:
        batch_op.drop_column("pieces")
