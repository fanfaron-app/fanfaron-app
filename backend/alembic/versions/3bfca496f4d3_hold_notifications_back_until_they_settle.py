"""hold notifications back until their change settles

Revision ID: 3bfca496f4d3
Revises: 4b7e2f9a1c3d
Create Date: 2026-12-15 09:49:05.916813

A new event, announcement, piece, setlist or expense claim, an invitation onto
the board and a deletion of the band now wait 30 seconds before they reach the
band. A row holds each one while it waits, with the state before the change.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "3bfca496f4d3"
down_revision: str | None = "4b7e2f9a1c3d"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the table of held notifications."""
    op.create_table(
        "pending_notification",
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("topic", sa.String(length=40), nullable=False),
        sa.Column("subject_id", sa.Uuid(), nullable=False),
        sa.Column("before", sa.JSON(), nullable=True),
        sa.Column("change_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("subject_id", "topic"),
    )


def downgrade() -> None:
    """Drop the table of held notifications."""
    op.drop_table("pending_notification")
