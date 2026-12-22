"""let invitations expire

Revision ID: 990d57598f89
Revises: 8256833e67d3
Create Date: 2026-12-13 18:01:03.876805

An invitation now lapses: 14 days for a board seat, 30 days otherwise. The
invitations waiting when this runs get their full time from now. An answered
one gets the date it would have had, which nothing reads.
"""

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
from alembic import op

from fanfaron.models.types import TZDateTime

# revision identifiers, used by Alembic.
revision: str = "990d57598f89"
down_revision: str | None = "8256833e67d3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The lifetimes when this ran. The settings may change later: this migration
# must not.
BOARD_LIFETIME = timedelta(days=14)
LIFETIME = timedelta(days=30)

invitation = sa.table(
    "invitation",
    sa.column("id", sa.Uuid()),
    sa.column("role", sa.String()),
    sa.column("resolved_at", TZDateTime()),
    sa.column("expires_at", TZDateTime()),
    sa.column("created_at", TZDateTime()),
)


def upgrade() -> None:
    """Add the EXPIRED outcome and the date each invitation lapses."""
    if op.get_bind().dialect.name == "postgresql":
        # Committed on its own: a value added inside a transaction cannot be
        # used until that transaction commits.
        with op.get_context().autocommit_block():
            op.execute("ALTER TYPE invitationoutcome ADD VALUE IF NOT EXISTS 'EXPIRED'")

    op.add_column("invitation", sa.Column("expires_at", TZDateTime(), nullable=True))

    conn = op.get_bind()
    now = datetime.now(UTC)
    rows = conn.execute(
        sa.select(
            invitation.c.id,
            invitation.c.role,
            invitation.c.resolved_at,
            invitation.c.created_at,
        )
    ).all()
    for row in rows:
        lifetime = BOARD_LIFETIME if row.role == "BOARD" else LIFETIME
        start = now if row.resolved_at is None else row.created_at
        conn.execute(
            invitation.update()
            .where(invitation.c.id == row.id)
            .values(expires_at=start + lifetime)
        )

    with op.batch_alter_table("invitation") as batch_op:
        batch_op.alter_column("expires_at", existing_type=TZDateTime(), nullable=False)


def downgrade() -> None:
    """Drop the date. An expired invitation reads as withdrawn, without the
    identifier a withdrawn one never keeps. PostgreSQL cannot drop a value from
    an enum type, so the value stays."""
    # Literals rather than bound strings: PostgreSQL compares an enum with an
    # untyped literal, not with a VARCHAR parameter.
    op.execute(
        "UPDATE invitation SET outcome = 'WITHDRAWN', identifier = NULL"
        " WHERE outcome = 'EXPIRED'"
    )
    with op.batch_alter_table("invitation") as batch_op:
        batch_op.drop_column("expires_at")
