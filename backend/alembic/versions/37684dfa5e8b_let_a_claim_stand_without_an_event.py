"""let a claim stand without an event

Revision ID: 37684dfa5e8b
Revises: fd534f429416
Create Date: 2026-11-21 08:18:37.486230

Some purchases belong to no event: the app subscription, gear for the band. A
claim now holds its band itself instead of reaching it through its event, and
carries the day of the purchase when it has no event. Deleting an event keeps
its claims, so the money paid back stays in the accounts.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "37684dfa5e8b"
down_revision: str | None = "fd534f429416"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# SQLite stores foreign keys unnamed. Batch mode applies this convention to the
# reflected table, so the old constraint has a name to drop by.
NAMING_CONVENTION = {
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
}

expense = sa.table(
    "expense",
    sa.column("event_id", sa.Uuid()),
    sa.column("fanfare_id", sa.Uuid()),
)
event = sa.table(
    "event",
    sa.column("id", sa.Uuid()),
    sa.column("fanfare_id", sa.Uuid()),
)


def _event_key_name() -> str:
    """The name of the expense → event foreign key in this database."""
    bind = op.get_bind()
    if bind.dialect.name == "sqlite":
        return "fk_expense_event_id_event"

    for fk in sa.inspect(bind).get_foreign_keys("expense"):
        if fk["constrained_columns"] == ["event_id"]:
            return str(fk["name"])

    raise RuntimeError("expense.event_id has no foreign key")


def upgrade() -> None:
    with op.batch_alter_table("expense") as batch_op:
        batch_op.add_column(sa.Column("fanfare_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("spent_on", sa.Date(), nullable=True))

    # Every claim so far has an event, and the event knows the band.
    op.execute(
        expense.update().values(
            fanfare_id=sa.select(event.c.fanfare_id)
            .where(event.c.id == expense.c.event_id)
            .scalar_subquery()
        )
    )

    key = _event_key_name()
    with op.batch_alter_table(
        "expense", naming_convention=NAMING_CONVENTION
    ) as batch_op:
        batch_op.alter_column("fanfare_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.create_index("ix_expense_fanfare_id", ["fanfare_id"], unique=False)
        batch_op.create_foreign_key(
            "expense_fanfare_id_fkey",
            "fanfare",
            ["fanfare_id"],
            ["id"],
            ondelete="CASCADE",
        )
        batch_op.alter_column("event_id", existing_type=sa.Uuid(), nullable=True)
        batch_op.drop_constraint(key, type_="foreignkey")
        batch_op.create_foreign_key(
            key, "event", ["event_id"], ["id"], ondelete="SET NULL"
        )


def downgrade() -> None:
    # A claim with no event has no place in the old schema.
    op.execute(expense.delete().where(expense.c.event_id.is_(None)))

    key = _event_key_name()
    with op.batch_alter_table(
        "expense", naming_convention=NAMING_CONVENTION
    ) as batch_op:
        batch_op.drop_constraint(key, type_="foreignkey")
        batch_op.create_foreign_key(
            key, "event", ["event_id"], ["id"], ondelete="CASCADE"
        )
        batch_op.alter_column("event_id", existing_type=sa.Uuid(), nullable=False)
        batch_op.drop_constraint("expense_fanfare_id_fkey", type_="foreignkey")
        batch_op.drop_index("ix_expense_fanfare_id")
        batch_op.drop_column("spent_on")
        batch_op.drop_column("fanfare_id")
