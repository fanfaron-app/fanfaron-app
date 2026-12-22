"""group the events of a festival or a tour

Revision ID: 78b5556551ef
Revises: 4b8d2e6f1a93
Create Date: 2026-12-11 20:03:20.391680

A group ties events together under one name, with notes for every musician,
private notes for the board and the group's organizers, files, and organizers
who edit the group and its events. Deleting a group keeps its events: the
database unlinks them.
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "78b5556551ef"
down_revision: str | None = "4b8d2e6f1a93"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FOREIGN_KEY = "fk_event_group_id_event_group"


def _timestamps() -> list[sa.Column]:
    """The columns every table carries."""
    return [
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
    ]


def upgrade() -> None:
    op.create_table(
        "event_group",
        *_timestamps(),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=200), nullable=False),
        sa.Column("notes", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("private_notes", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("event_group") as batch_op:
        batch_op.create_index("ix_event_group_fanfare_id", ["fanfare_id"], unique=False)

    op.create_table(
        "event_group_organizer",
        *_timestamps(),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("musician_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["event_group.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["musician_id"], ["musician.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("event_group_organizer") as batch_op:
        batch_op.create_index(
            "ix_event_group_organizer_group_id", ["group_id"], unique=False
        )
        batch_op.create_index(
            "ix_event_group_organizer_musician_id", ["musician_id"], unique=False
        )

    op.create_table(
        "event_group_attachment",
        *_timestamps(),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("group_id", sa.Uuid(), nullable=False),
        sa.Column("filename", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("original_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("content_type", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["group_id"], ["event_group.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("event_group_attachment") as batch_op:
        batch_op.create_index(
            "ix_event_group_attachment_group_id", ["group_id"], unique=False
        )

    with op.batch_alter_table("event") as batch_op:
        batch_op.add_column(sa.Column("group_id", sa.Uuid(), nullable=True))
        batch_op.create_index("ix_event_group_id", ["group_id"], unique=False)
        batch_op.create_foreign_key(
            FOREIGN_KEY, "event_group", ["group_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    with op.batch_alter_table("event") as batch_op:
        batch_op.drop_constraint(FOREIGN_KEY, type_="foreignkey")
        batch_op.drop_index("ix_event_group_id")
        batch_op.drop_column("group_id")

    with op.batch_alter_table("event_group_attachment") as batch_op:
        batch_op.drop_index("ix_event_group_attachment_group_id")

    op.drop_table("event_group_attachment")

    with op.batch_alter_table("event_group_organizer") as batch_op:
        batch_op.drop_index("ix_event_group_organizer_musician_id")
        batch_op.drop_index("ix_event_group_organizer_group_id")

    op.drop_table("event_group_organizer")

    with op.batch_alter_table("event_group") as batch_op:
        batch_op.drop_index("ix_event_group_fanfare_id")

    op.drop_table("event_group")
