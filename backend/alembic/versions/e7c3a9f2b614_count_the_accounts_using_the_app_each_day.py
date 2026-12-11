"""count the accounts using the app each day

Revision ID: e7c3a9f2b614
Revises: d2b7e5c91a48
Create Date: 2026-12-03 15:00:00.000000

A nightly job records how many accounts used the app, so that the backoffice can
show the weeks gone by. Only totals: nothing tells who.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "e7c3a9f2b614"
down_revision: str | None = "d2b7e5c91a48"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "daily_usage",
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("active_1d", sa.Integer(), nullable=False),
        sa.Column("active_7d", sa.Integer(), nullable=False),
        sa.Column("active_30d", sa.Integer(), nullable=False),
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.PrimaryKeyConstraint("day"),
    )


def downgrade() -> None:
    op.drop_table("daily_usage")
