"""move pending invitations to their own table

Revision ID: 8256833e67d3
Revises: 78b5556551ef
Create Date: 2026-12-13 16:48:20

An invitation used to be a musician row marked pending. It now has a table of
its own, and a musician row is a membership that was accepted. Answered
invitations stay, with their outcome.

Each pending row becomes an invitation. A row nothing points at is deleted, and
its invitation keeps its id. A row with a past in the band is a former member
invited again: it stays, as a member who left, and the invitation points at it.
Nothing in the schema kept an account to one membership per band. Now a unique
constraint does: a former member who comes back gets their old membership back.

Their departure date was lost when they were invited again, so it takes the date
of the invitation. A former member invited again before invitations had a date
carries their first arrival there: the last change to the row stands in for it.
"""

from collections.abc import Sequence
from uuid import UUID, uuid7

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

from fanfaron.models.base import new_calendar_token
from fanfaron.models.types import TZDateTime

# revision identifiers, used by Alembic.
revision: str = "8256833e67d3"
down_revision: str | None = "78b5556551ef"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The type already exists on PostgreSQL. create_type=False keeps create_table
# from emitting a CREATE TYPE that would fail; on SQLite it is a VARCHAR.
musician_role = postgresql.ENUM(
    "MEMBER", "BOARD", "GUEST", name="musicianrole", create_type=False
)
OUTCOMES = ("ACCEPTED", "DECLINED", "WITHDRAWN")
PENDING = "resolved_at IS NULL"

musician = sa.table(
    "musician",
    sa.column("id", sa.Uuid()),
    sa.column("user_id", sa.Uuid()),
    sa.column("fanfare_id", sa.Uuid()),
    sa.column("role", musician_role),
    sa.column("is_pending", sa.Boolean()),
    sa.column("invited_identifier", sa.String()),
    sa.column("invited_at", TZDateTime()),
    sa.column("left_at", TZDateTime()),
    sa.column("calendar_token", sa.String()),
    sa.column("created_at", TZDateTime()),
    sa.column("updated_at", TZDateTime()),
)
invitation = sa.table(
    "invitation",
    sa.column("id", sa.Uuid()),
    sa.column("fanfare_id", sa.Uuid()),
    sa.column("user_id", sa.Uuid()),
    sa.column("musician_id", sa.Uuid()),
    sa.column("identifier", sa.String()),
    sa.column("role", musician_role),
    sa.column("resolved_at", TZDateTime()),
    sa.column("created_at", TZDateTime()),
    sa.column("updated_at", TZDateTime()),
)


def _musician_refs(column: str = "musician_id") -> list[tuple[str, str]]:
    """The tables that hold what a member did in the band."""
    return [
        ("attendance", column),
        ("event_organizer", column),
        ("event_group_organizer", column),
        ("expense", column),
        ("announcement", "author_id"),
        ("announcement_read_receipt", column),
        ("piece_arranger", column),
        ("activity", column),
    ]


def _has_past(conn: sa.Connection, musician_id: UUID) -> bool:
    """Whether anything in the band points at this musician."""
    for table, column in _musician_refs():
        ref = sa.table(table, sa.column(column, sa.Uuid()))
        found = conn.execute(
            sa.select(sa.literal(1)).where(ref.c[column] == musician_id).limit(1)
        ).first()
        if found is not None:
            return True

    return False


def upgrade() -> None:
    op.create_table(
        "invitation",
        sa.Column("created_at", TZDateTime(), nullable=False),
        sa.Column("updated_at", TZDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("musician_id", sa.Uuid(), nullable=True),
        sa.Column("identifier", sa.String(), nullable=True),
        sa.Column("role", musician_role, nullable=False),
        sa.Column("invited_by_id", sa.Uuid(), nullable=True),
        sa.Column("resolved_at", TZDateTime(), nullable=True),
        sa.Column(
            "outcome", sa.Enum(*OUTCOMES, name="invitationoutcome"), nullable=True
        ),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["musician_id"], ["musician.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["invited_by_id"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("invitation") as batch_op:
        batch_op.create_index("ix_invitation_fanfare_id", ["fanfare_id"])
        batch_op.create_index("ix_invitation_user_id", ["user_id"])
        batch_op.create_index("ix_invitation_musician_id", ["musician_id"])
        batch_op.create_index(
            "uq_invitation_pending_per_user",
            ["fanfare_id", "user_id"],
            unique=True,
            postgresql_where=sa.text(PENDING),
            sqlite_where=sa.text(PENDING),
        )

    conn = op.get_bind()
    pending = conn.execute(
        sa.select(
            musician.c.id,
            musician.c.user_id,
            musician.c.fanfare_id,
            musician.c.role,
            musician.c.invited_identifier,
            musician.c.invited_at,
            musician.c.created_at,
            musician.c.updated_at,
        ).where(musician.c.is_pending == sa.true())
    ).all()
    for row in pending:
        invited_at = row.invited_at or row.created_at
        kept = _has_past(conn, row.id)
        if kept and invited_at == row.created_at:
            # Invited again before invitations had a date: d2b7e5c91a48 gave
            # them the date the member first joined. The last change to the
            # row is the nearest date after the invitation.
            invited_at = row.updated_at

        if kept:
            conn.execute(
                musician.update()
                .where(musician.c.id == row.id)
                .values(left_at=invited_at, role="MEMBER")
            )
        else:
            # Delete the row's notification settings and pending notices with it.
            for table in ("notificationpreference", "attendance_notice"):
                ref = sa.table(table, sa.column("musician_id", sa.Uuid()))
                conn.execute(ref.delete().where(ref.c.musician_id == row.id))

            conn.execute(musician.delete().where(musician.c.id == row.id))

        conn.execute(
            invitation.insert().values(
                id=uuid7() if kept else row.id,
                fanfare_id=row.fanfare_id,
                user_id=row.user_id,
                musician_id=row.id if kept else None,
                identifier=row.invited_identifier,
                role=row.role,
                created_at=invited_at,
                updated_at=invited_at,
            )
        )

    with op.batch_alter_table("musician") as batch_op:
        batch_op.drop_column("is_pending")
        batch_op.drop_column("invited_identifier")
        batch_op.drop_column("invited_at")
        batch_op.create_unique_constraint(
            "uq_musician_user_fanfare", ["user_id", "fanfare_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("musician") as batch_op:
        batch_op.drop_constraint("uq_musician_user_fanfare", type_="unique")
        batch_op.add_column(
            sa.Column(
                "is_pending", sa.Boolean(), nullable=False, server_default=sa.false()
            )
        )
        batch_op.add_column(sa.Column("invited_identifier", sa.String(), nullable=True))
        batch_op.add_column(sa.Column("invited_at", TZDateTime(), nullable=True))

    conn = op.get_bind()
    pending = conn.execute(
        sa.select(
            invitation.c.id,
            invitation.c.fanfare_id,
            invitation.c.user_id,
            invitation.c.musician_id,
            invitation.c.identifier,
            invitation.c.role,
            invitation.c.created_at,
        ).where(invitation.c.resolved_at.is_(None))
    ).all()
    for row in pending:
        values = {
            "is_pending": True,
            "invited_identifier": row.identifier,
            "invited_at": row.created_at,
            "role": row.role,
            "left_at": None,
        }
        if row.musician_id is not None:
            conn.execute(
                musician.update()
                .where(musician.c.id == row.musician_id)
                .values(**values)
            )
        else:
            conn.execute(
                musician.insert().values(
                    id=row.id,
                    user_id=row.user_id,
                    fanfare_id=row.fanfare_id,
                    calendar_token=new_calendar_token(),
                    created_at=row.created_at,
                    updated_at=row.created_at,
                    **values,
                )
            )

    with op.batch_alter_table("musician") as batch_op:
        batch_op.alter_column("is_pending", server_default=None)

    with op.batch_alter_table("invitation") as batch_op:
        batch_op.drop_index("uq_invitation_pending_per_user")
        batch_op.drop_index("ix_invitation_musician_id")
        batch_op.drop_index("ix_invitation_user_id")
        batch_op.drop_index("ix_invitation_fanfare_id")

    op.drop_table("invitation")
    sa.Enum(name="invitationoutcome").drop(conn, checkfirst=True)
