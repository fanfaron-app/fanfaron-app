"""updated_at where rows are updated

Revision ID: 9c2d5b71ae03
Revises: 2eb886435b2c
Create Date: 2026-08-26 16:41:03.220118

"""

from collections.abc import Sequence
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "9c2d5b71ae03"
down_revision: str | None = "2eb886435b2c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# Tables whose rows the application updates after insertion, and which had no
# `updated_at` to show it. Established by reading every attribute assignment in
# the code rather than by guessing from the shape of a table: `setattr` in six
# handlers and one subscript assignment (`by_id[id].position = …`) are why a
# plain search for `x.field =` misses several of these.
#
# The tables left out are the other side of that reading — rows only ever
# inserted and deleted: activity, announcement_read_receipt, expense_attachment,
# piece_attachment, piece_arranger, invitationlink, otpcode and
# part_instrument. Giving them the column would have it claim to track something
# nothing changes.
WITH_CREATED_AT: tuple[str, ...] = (
    "announcement_attachment",
    "event_attachment",
    "event_organizer",
    "instrument",
    "part",
    "pupitre",
    "pushsubscription",
    "user",
)

# The same, for the three that had no timestamps at all.
WITHOUT_CREATED_AT: tuple[str, ...] = (
    "event_setlist",
    "notificationpreference",
    "setlist_item",
)


def upgrade() -> None:
    for table in WITH_CREATED_AT:
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(sa.Column("updated_at", sa.DateTime(), nullable=True))

        # A row that has never been updated was last written when it was
        # created, so `created_at` is the truthful backfill — not the moment this
        # migration happens to run, which would date every existing row to the
        # deployment.
        op.execute(f'UPDATE "{table}" SET updated_at = created_at')  # noqa: S608
        with op.batch_alter_table(table) as batch_op:
            batch_op.alter_column("updated_at", nullable=False)

    for table in WITHOUT_CREATED_AT:
        with op.batch_alter_table(table) as batch_op:
            batch_op.add_column(sa.Column("created_at", sa.DateTime(), nullable=True))
            batch_op.add_column(sa.Column("updated_at", sa.DateTime(), nullable=True))

        # Nothing here records when these rows appeared, so both columns can only
        # say "tracking started here". The alternative was leaving them nullable
        # for ever to preserve that ignorance, which every reader would then have
        # to handle.
        #
        # The instant comes from Python rather than CURRENT_TIMESTAMP: these
        # columns hold naive UTC, and what Postgres puts in one from
        # CURRENT_TIMESTAMP depends on the session's TimeZone, so the same
        # migration would write a different wall clock on a differently
        # configured server.
        op.execute(
            sa.text(  # noqa: S608
                f'UPDATE "{table}" SET created_at = :now, updated_at = :now'
            ).bindparams(now=datetime.now(UTC).replace(tzinfo=None))
        )
        with op.batch_alter_table(table) as batch_op:
            batch_op.alter_column("created_at", nullable=False)
            batch_op.alter_column("updated_at", nullable=False)


def downgrade() -> None:
    for table in WITH_CREATED_AT:
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_column("updated_at")

    for table in WITHOUT_CREATED_AT:
        with op.batch_alter_table(table) as batch_op:
            batch_op.drop_column("updated_at")
            batch_op.drop_column("created_at")
