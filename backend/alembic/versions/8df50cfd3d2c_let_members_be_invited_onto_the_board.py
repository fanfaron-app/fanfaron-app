"""let members be invited onto the board

Revision ID: 8df50cfd3d2c
Revises: 990d57598f89
Create Date: 2026-12-13 20:34:36.971094

A member joins the board by accepting an invitation, like a newcomer joins the
band. The invitation says which of the two it is. The board's feed also learns
that a member turned the board down.
"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

from fanfaron.models.types import TZDateTime

# revision identifiers, used by Alembic.
revision: str = "8df50cfd3d2c"
down_revision: str | None = "990d57598f89"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

invitation_kind = sa.Enum("BAND", "BOARD", name="invitationkind")

invitation = sa.table(
    "invitation",
    sa.column("kind", sa.String()),
    sa.column("outcome", sa.String()),
    sa.column("resolved_at", TZDateTime()),
)


def upgrade() -> None:
    """Add the kind of each invitation, and the activity of a declined board."""
    conn = op.get_bind()
    if conn.dialect.name == "postgresql":
        # Committed on its own: a value added inside a transaction cannot be
        # used until that transaction commits.
        with op.get_context().autocommit_block():
            op.execute(
                "ALTER TYPE activitytype ADD VALUE IF NOT EXISTS 'BOARD_DECLINED'"
                " BEFORE 'EVENT_HELD'"
            )

    # Unlike create_table, add_column does not emit the CREATE TYPE that
    # PostgreSQL needs first. No-op on SQLite, which has no native enum.
    invitation_kind.create(conn, checkfirst=True)
    op.add_column("invitation", sa.Column("kind", invitation_kind, nullable=True))
    # Every invitation so far brought someone into the band.
    op.execute("UPDATE invitation SET kind = 'BAND'")
    with op.batch_alter_table("invitation") as batch_op:
        batch_op.alter_column("kind", existing_type=invitation_kind, nullable=False)


def downgrade() -> None:
    """Drop the kind. An invitation onto the board still waiting reads as
    withdrawn: without its kind it would offer a member the band they are in.
    PostgreSQL cannot drop a value from an enum type, so the activity type
    keeps it, unused."""
    # The resolution date goes through the column type, which stores it the
    # way each database expects. The rest are literals: PostgreSQL compares an
    # enum with an untyped literal, not with a VARCHAR parameter.
    op.get_bind().execute(
        invitation.update()
        .where(
            sa.text("kind = 'BOARD'"),
            invitation.c.resolved_at.is_(None),
        )
        .values(resolved_at=datetime.now(UTC))
    )
    op.execute(
        "UPDATE invitation SET outcome = 'WITHDRAWN'"
        " WHERE kind = 'BOARD' AND outcome IS NULL"
    )
    op.execute("DELETE FROM activity WHERE type = 'BOARD_DECLINED'")
    with op.batch_alter_table("invitation") as batch_op:
        batch_op.drop_column("kind")

    invitation_kind.drop(op.get_bind(), checkfirst=True)
