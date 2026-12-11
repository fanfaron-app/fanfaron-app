"""give a piece its duration

Revision ID: 4b8d2e6f1a93
Revises: 7e3a9c1d2b40
Create Date: 2026-12-11 13:00:00.000000

A piece can carry how long the band plays it, in seconds. It stays empty
until someone types it in, so every existing piece has none.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "4b8d2e6f1a93"
down_revision: str | Sequence[str] | None = "7e3a9c1d2b40"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the duration, empty for every piece."""
    with op.batch_alter_table("piece") as batch_op:
        batch_op.add_column(sa.Column("duration_seconds", sa.Integer(), nullable=True))
        batch_op.create_check_constraint(
            "ck_piece_duration_positive",
            "duration_seconds IS NULL OR duration_seconds > 0",
        )


def downgrade() -> None:
    """Drop the duration."""
    with op.batch_alter_table("piece") as batch_op:
        batch_op.drop_constraint("ck_piece_duration_positive", type_="check")
        batch_op.drop_column("duration_seconds")
