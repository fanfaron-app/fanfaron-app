"""record when a musician was invited

Revision ID: d2b7e5c91a48
Revises: c4e8a1f05d37
Create Date: 2026-12-03 12:00:00.000000

The backoffice lists the board invitations left unanswered for a week. The row's
own dates cannot tell when the invitation went out: `updated_at` moves with any
change to the row, and `created_at` stays from an earlier membership when a
former musician is invited again. The rows invited so far take their creation
date, the best guess there is.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "d2b7e5c91a48"
down_revision: str | None = "c4e8a1f05d37"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("musician", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("invited_at", fanfaron.models.types.TZDateTime(), nullable=True)
        )

    op.execute(
        "UPDATE musician SET invited_at = created_at "
        "WHERE invited_identifier IS NOT NULL"
    )


def downgrade() -> None:
    with op.batch_alter_table("musician", schema=None) as batch_op:
        batch_op.drop_column("invited_at")
