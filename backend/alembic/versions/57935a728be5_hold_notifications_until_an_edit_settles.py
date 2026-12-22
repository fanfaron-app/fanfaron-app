"""hold notifications until an edit settles

Revision ID: 57935a728be5
Revises: b8e4d2a6c0f3
Create Date: 2026-11-08 06:00:00.000000

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

# revision identifiers, used by Alembic.
revision: str = "57935a728be5"
down_revision: str | None = "b8e4d2a6c0f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Both types already exist on PostgreSQL. create_type=False keeps create_table
# from emitting a CREATE TYPE that would fail; on SQLite they are VARCHARs.
musician_role = postgresql.ENUM(
    "MEMBER", "BOARD", "GUEST", name="musicianrole", create_type=False
)
attendance_status = postgresql.ENUM(
    "PRESENT",
    "ABSENT",
    "MAYBE",
    "NOT_ANSWERED",
    name="attendancestatus",
    create_type=False,
)


def upgrade() -> None:
    # Nothing is waiting to be notified yet, so every new column starts empty.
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

    op.create_table(
        "attendance_notice",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("musician_id", sa.Uuid(), nullable=False),
        sa.Column("status_before", attendance_status, nullable=False),
        sa.Column("instrument_before", sa.Uuid(), nullable=True),
        sa.Column("change_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(["event_id"], ["event.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["musician_id"], ["musician.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("event_id", "musician_id"),
    )


def downgrade() -> None:
    op.drop_table("attendance_notice")
    with op.batch_alter_table("musician") as batch_op:
        batch_op.drop_column("role_change_id")
        batch_op.drop_column("role_before_change")

    with op.batch_alter_table("event") as batch_op:
        batch_op.drop_column("status_change_id")
        batch_op.drop_column("status_before_change")
