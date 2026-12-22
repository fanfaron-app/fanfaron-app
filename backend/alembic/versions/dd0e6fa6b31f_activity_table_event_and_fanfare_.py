"""activity table, event and fanfare columns, unaccent

Revision ID: dd0e6fa6b31f
Revises: 767d413ebb0e
Create Date: 2026-07-18 01:13:14.518811

"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "dd0e6fa6b31f"
down_revision: str | None = "767d413ebb0e"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # Required by the accent-insensitive search (services use unaccent()).
    # SQLite, which dev and e2e run on, registers its own unaccent() function
    # instead and rejects this statement outright.
    if op.get_bind().dialect.name == "postgresql":
        op.execute("CREATE EXTENSION IF NOT EXISTS unaccent")

    op.create_table(
        "activity",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=False),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column(
            "type",
            sa.Enum(
                "EVENT_CREATED",
                "EVENT_CONFIRMED",
                "EVENT_CANCELLED",
                "EVENT_BECAME_PLAYABLE",
                "EVENT_BECAME_UNPLAYABLE",
                "PIECE_ADDED",
                "ANNOUNCEMENT_PUBLISHED",
                "EXPENSE_SUBMITTED",
                "EXPENSE_REIMBURSED",
                "EXPENSE_REFUSED",
                "MEMBER_JOINED",
                "MEMBER_LEFT",
                "BOARD_GRANTED",
                "BOARD_REVOKED",
                name="activitytype",
            ),
            nullable=False,
        ),
        sa.Column(
            "target_type",
            sa.Enum(
                "EVENT",
                "PIECE",
                "ANNOUNCEMENT",
                "EXPENSE",
                "MUSICIAN",
                name="activitytargettype",
            ),
            nullable=True,
        ),
        sa.Column("target_id", sa.Uuid(), nullable=True),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.Column(
            "visibility",
            sa.Enum("ALL", "BOARD", "USER", name="activityvisibility"),
            nullable=False,
        ),
        sa.Column("visible_to_user_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["actor_id"],
            ["user.id"],
        ),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(
            ["visible_to_user_id"],
            ["user.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_activity_feed", "activity", ["fanfare_id", "id"], unique=False)
    with op.batch_alter_table("event") as batch_op:
        batch_op.add_column(
            sa.Column("notified_unplayable", sa.Boolean(), nullable=False)
        )
        batch_op.alter_column("name", existing_type=sa.VARCHAR(), nullable=True)

    with op.batch_alter_table("fanfare") as batch_op:
        batch_op.add_column(
            sa.Column(
                "announcements_enabled",
                sa.Boolean(),
                server_default=sa.text("true"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "events_enabled",
                sa.Boolean(),
                server_default=sa.text("true"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "partitions_enabled",
                sa.Boolean(),
                server_default=sa.text("true"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "setlists_enabled",
                sa.Boolean(),
                server_default=sa.text("true"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "expenses_enabled",
                sa.Boolean(),
                server_default=sa.text("true"),
                nullable=False,
            )
        )

    with op.batch_alter_table("musician") as batch_op:
        batch_op.add_column(
            sa.Column(
                "last_activity_seen_at",
                fanfaron.models.types.TZDateTime(),
                nullable=True,
            )
        )
        batch_op.add_column(
            sa.Column(
                "share_email",
                sa.Boolean(),
                server_default=sa.text("true"),
                nullable=False,
            )
        )
        batch_op.add_column(
            sa.Column(
                "share_phone",
                sa.Boolean(),
                server_default=sa.text("false"),
                nullable=False,
            )
        )

    op.create_table(
        "invitationlink",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=False),
        sa.Column("token", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column("expires_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["created_by"], ["user.id"]),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"]),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_invitationlink_fanfare_id", "invitationlink", ["fanfare_id"], unique=False
    )
    op.create_index("ix_invitationlink_token", "invitationlink", ["token"], unique=True)
    with op.batch_alter_table("notificationpreference") as batch_op:
        batch_op.add_column(sa.Column("expenses", sa.Boolean(), nullable=False))
    # ### end Alembic commands ###


def downgrade() -> None:
    # ### commands auto generated by Alembic - please adjust! ###
    with op.batch_alter_table("notificationpreference") as batch_op:
        batch_op.drop_column("expenses")

    op.drop_index("ix_invitationlink_token", table_name="invitationlink")
    op.drop_index("ix_invitationlink_fanfare_id", table_name="invitationlink")
    op.drop_table("invitationlink")
    with op.batch_alter_table("musician") as batch_op:
        batch_op.drop_column("share_phone")
        batch_op.drop_column("share_email")
        batch_op.drop_column("last_activity_seen_at")

    with op.batch_alter_table("fanfare") as batch_op:
        batch_op.drop_column("expenses_enabled")
        batch_op.drop_column("setlists_enabled")
        batch_op.drop_column("partitions_enabled")
        batch_op.drop_column("events_enabled")
        batch_op.drop_column("announcements_enabled")

    with op.batch_alter_table("event") as batch_op:
        batch_op.alter_column("name", existing_type=sa.VARCHAR(), nullable=False)
        batch_op.drop_column("notified_unplayable")

    op.drop_index("ix_activity_feed", table_name="activity")
    op.drop_table("activity")
    if op.get_bind().dialect.name == "postgresql":
        op.execute("DROP EXTENSION IF EXISTS unaccent")

    # ### end Alembic commands ###
    # Dropping a table leaves its enum type behind on PostgreSQL, and the next
    # upgrade then fails on "type already exists". No-op on SQLite.
    for enum in ("activitytype", "activitytargettype", "activityvisibility"):
        sa.Enum(name=enum).drop(op.get_bind(), checkfirst=True)
