"""deletions cascade from the row they hang off

Revision ID: c7a4e91b6d38
Revises: 984969e82eda
Create Date: 2026-08-15 14:02:37.114905

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c7a4e91b6d38"
down_revision: str | None = "984969e82eda"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# (table, column, referred table, ON DELETE). Everything that only exists as
# part of another row goes with it; the four SET NULL are the optional
# references, where the row outlives what it points at — a member keeps their
# attendance when the instrument they picked is retired. piece_arranger is the
# exception among the nullable ones: its check constraint forbids a row that
# names nobody, so a credit cannot survive the member it points at.
#
# activity.fanfare_id is absent: it has cascaded since dd0e6fa6b31f.
FOREIGN_KEYS: tuple[tuple[str, str, str, str], ...] = (
    ("activity", "actor_id", "user", "SET NULL"),
    ("activity", "visible_to_user_id", "user", "SET NULL"),
    ("announcement", "fanfare_id", "fanfare", "CASCADE"),
    ("announcement", "author_id", "musician", "CASCADE"),
    ("announcement_attachment", "announcement_id", "announcement", "CASCADE"),
    ("announcement_read_receipt", "announcement_id", "announcement", "CASCADE"),
    ("announcement_read_receipt", "musician_id", "musician", "CASCADE"),
    ("attendance", "event_id", "event", "CASCADE"),
    ("attendance", "musician_id", "musician", "CASCADE"),
    ("attendance", "alternate_instrument_id", "instrument", "SET NULL"),
    ("event", "fanfare_id", "fanfare", "CASCADE"),
    ("event_attachment", "event_id", "event", "CASCADE"),
    ("event_organizer", "event_id", "event", "CASCADE"),
    ("event_organizer", "musician_id", "musician", "CASCADE"),
    ("event_setlist", "event_id", "event", "CASCADE"),
    ("event_setlist", "setlist_id", "setlist", "CASCADE"),
    ("expense", "event_id", "event", "CASCADE"),
    ("expense", "musician_id", "musician", "CASCADE"),
    ("expense_attachment", "expense_id", "expense", "CASCADE"),
    ("instrument", "fanfare_id", "fanfare", "CASCADE"),
    ("invitationlink", "fanfare_id", "fanfare", "CASCADE"),
    ("invitationlink", "created_by", "user", "CASCADE"),
    ("musician", "user_id", "user", "CASCADE"),
    ("musician", "fanfare_id", "fanfare", "CASCADE"),
    ("musician", "primary_instrument_id", "instrument", "SET NULL"),
    ("notificationpreference", "musician_id", "musician", "CASCADE"),
    ("part", "piece_id", "piece", "CASCADE"),
    ("part_instrument", "part_id", "part", "CASCADE"),
    ("part_instrument", "instrument_id", "instrument", "CASCADE"),
    ("piece", "fanfare_id", "fanfare", "CASCADE"),
    ("piece_arranger", "piece_id", "piece", "CASCADE"),
    ("piece_arranger", "musician_id", "musician", "CASCADE"),
    ("piece_attachment", "piece_id", "piece", "CASCADE"),
    ("pupitre", "fanfare_id", "fanfare", "CASCADE"),
    ("pupitre", "instrument_id", "instrument", "CASCADE"),
    ("pushsubscription", "user_id", "user", "CASCADE"),
    ("setlist", "fanfare_id", "fanfare", "CASCADE"),
    ("setlist_item", "setlist_id", "setlist", "CASCADE"),
    ("setlist_item", "piece_id", "piece", "CASCADE"),
)

# SQLite stores foreign keys unnamed, and a constraint cannot be dropped
# without a name. Batch mode applies this convention to the reflected table so
# the drops below have something to address.
NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}


def _by_table() -> dict[str, list[tuple[str, str, str]]]:
    """Group the foreign keys per table, one table rebuild covering them all."""
    grouped: dict[str, list[tuple[str, str, str]]] = {}
    for table, column, referred, ondelete in FOREIGN_KEYS:
        grouped.setdefault(table, []).append((column, referred, ondelete))

    return grouped


def _rewrite(*, with_ondelete: bool) -> None:
    """Recreate every foreign key above, with or without its ON DELETE."""
    bind = op.get_bind()

    if bind.dialect.name == "sqlite":
        for table, foreign_keys in _by_table().items():
            with op.batch_alter_table(
                table, naming_convention=NAMING_CONVENTION
            ) as batch_op:
                for column, referred, _ in foreign_keys:
                    batch_op.drop_constraint(
                        f"fk_{table}_{column}_{referred}", type_="foreignkey"
                    )

                for column, referred, ondelete in foreign_keys:
                    batch_op.create_foreign_key(
                        f"fk_{table}_{column}_{referred}",
                        referred,
                        [column],
                        ["id"],
                        ondelete=ondelete if with_ondelete else None,
                    )

        return

    inspector = sa.inspect(bind)
    for table, foreign_keys in _by_table().items():
        named = {
            tuple(fk["constrained_columns"]): fk["name"]
            for fk in inspector.get_foreign_keys(table)
        }
        for column, referred, ondelete in foreign_keys:
            op.drop_constraint(named[(column,)], table, type_="foreignkey")
            op.create_foreign_key(
                f"{table}_{column}_fkey",
                table,
                referred,
                [column],
                ["id"],
                ondelete=ondelete if with_ondelete else None,
            )


def upgrade() -> None:
    _rewrite(with_ondelete=True)


def downgrade() -> None:
    _rewrite(with_ondelete=False)
