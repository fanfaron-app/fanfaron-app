"""publish the public events of a band

Revision ID: 0b151b582efe
Revises: c7251939f576
Create Date: 2026-12-09 17:30:00.000000

Whether an event is on the band's public calendar, and the secret of that
calendar's address. The events still to come follow the rule a new event
follows: busking, festivals and contracts are public, the rest private. The
past ones stay private: nobody on the board has looked at them, and a past
contract is often a private party.
"""

import secrets
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

import sqlalchemy as sa
import sqlmodel
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "0b151b582efe"
down_revision: str | None = "c7251939f576"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# The types of `public_by_default`, copied rather than imported: a migration
# keeps doing what it did when it was written, whatever the rule becomes.
PUBLIC_TYPES = ("BUSKING", "FESTIVAL", "CONTRACT")


def upgrade() -> None:
    with op.batch_alter_table("event") as batch_op:
        batch_op.add_column(
            sa.Column(
                "is_public", sa.Boolean(), server_default=sa.false(), nullable=False
            )
        )

    connection = op.get_bind()
    # "Still to come" is `not_over_clause` as it stands today, written out:
    # an all-day event lasts until its last day is over, and a timed one with
    # no end counts as going on for a day.
    now = datetime.now(UTC)
    when = fanfaron.models.types.TZDateTime()
    connection.execute(
        sa.text(
            "UPDATE event SET is_public = :yes"
            " WHERE event_type IN :types AND ("
            " (all_day AND COALESCE(end_date, start_date) >= :day_before)"
            " OR (NOT all_day AND end_date IS NOT NULL"
            " AND end_date >= start_date AND end_date >= :now)"
            " OR (NOT all_day AND (end_date IS NULL OR end_date < start_date)"
            " AND start_date >= :day_before))"
        ).bindparams(
            sa.bindparam("types", expanding=True),
            sa.bindparam("now", type_=when),
            sa.bindparam("day_before", type_=when),
        ),
        {
            "yes": True,
            "types": list(PUBLIC_TYPES),
            "now": now,
            "day_before": now - timedelta(days=1),
        },
    )

    # Unique, so each band gets its own token before the column turns non-null
    # and the index is built, as with the members' feed tokens.
    with op.batch_alter_table("fanfare") as batch_op:
        batch_op.add_column(
            sa.Column(
                "public_calendar_token",
                sqlmodel.sql.sqltypes.AutoString(),
                nullable=True,
            )
        )

    ids = connection.execute(sa.text("SELECT id FROM fanfare")).scalars().all()
    for row_id in ids:
        connection.execute(
            sa.text("UPDATE fanfare SET public_calendar_token = :token WHERE id = :id"),
            {"token": secrets.token_urlsafe(32), "id": row_id},
        )

    with op.batch_alter_table("fanfare") as batch_op:
        batch_op.alter_column(
            "public_calendar_token",
            existing_type=sqlmodel.sql.sqltypes.AutoString(),
            nullable=False,
        )
        batch_op.create_index(
            "ix_fanfare_public_calendar_token", ["public_calendar_token"], unique=True
        )


def downgrade() -> None:
    with op.batch_alter_table("fanfare") as batch_op:
        batch_op.drop_index("ix_fanfare_public_calendar_token")
        batch_op.drop_column("public_calendar_token")

    with op.batch_alter_table("event") as batch_op:
        batch_op.drop_column("is_public")
