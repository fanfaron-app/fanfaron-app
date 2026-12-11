"""record the reminders sent to a board before its band becomes read-only

Revision ID: e7c31a9f5b20
Revises: d3248addec15
Create Date: 2026-11-18 18:40:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e7c31a9f5b20"
down_revision: str | None = "d3248addec15"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# A new type: create_table creates it on PostgreSQL; on SQLite it is a VARCHAR.
reminder_kind = sa.Enum("MONTH_LEFT", "WEEK_LEFT", "READ_ONLY", name="reminderkind")


def upgrade() -> None:
    op.create_table(
        "cover_reminder",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=False),
        sa.Column("cover_end", sa.DateTime(), nullable=False),
        sa.Column("kind", reminder_kind, nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fanfare_id", "cover_end", "kind"),
    )


def downgrade() -> None:
    op.drop_table("cover_reminder")
    reminder_kind.drop(op.get_bind(), checkfirst=True)
