"""add the getting started card

Revision ID: c4e8a1f05d37
Revises: b7d41c2e9a10
Create Date: 2026-12-03 10:00:00.000000

The bands created from now on show their board a getting started card. The
existing bands do not: they are already running. Each board member can close
the card for themselves.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "c4e8a1f05d37"
down_revision: str | None = "b7d41c2e9a10"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("fanfare", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "shows_getting_started",
                sa.Boolean(),
                server_default=sa.false(),
                nullable=False,
            )
        )

    with op.batch_alter_table("musician", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "getting_started_closed_at",
                fanfaron.models.types.TZDateTime(),
                nullable=True,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("musician", schema=None) as batch_op:
        batch_op.drop_column("getting_started_closed_at")

    with op.batch_alter_table("fanfare", schema=None) as batch_op:
        batch_op.drop_column("shows_getting_started")
