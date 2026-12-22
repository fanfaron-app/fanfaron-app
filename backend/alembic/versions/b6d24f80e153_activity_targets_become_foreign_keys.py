"""Activity targets become foreign keys

Revision ID: b6d24f80e153
Revises: a3f1c05e97d2
Create Date: 2026-08-15

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "b6d24f80e153"
down_revision: str | None = "a3f1c05e97d2"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# (column, referred table, the target_type value it replaces)
TARGETS = (
    ("event_id", "event", "EVENT"),
    ("piece_id", "piece", "PIECE"),
    ("announcement_id", "announcement", "ANNOUNCEMENT"),
    ("expense_id", "expense", "EXPENSE"),
    ("musician_id", "musician", "MUSICIAN"),
)

CHECK_NAME = "ck_activity_one_target"
CHECK = (
    " + ".join(
        f"(CASE WHEN {column} IS NULL THEN 0 ELSE 1 END)" for column, _, _ in TARGETS
    )
    + " <= 1"
)


def _fk_name(column: str, referred: str) -> str:
    """SQLite stores foreign keys unnamed, so batch mode has to name them."""
    return f"fk_activity_{column}_{referred}"


def upgrade() -> None:
    bind = op.get_bind()
    sqlite = bind.dialect.name == "sqlite"

    if sqlite:
        with op.batch_alter_table("activity") as batch_op:
            for column, referred, _ in TARGETS:
                batch_op.add_column(sa.Column(column, sa.CHAR(32), nullable=True))
                batch_op.create_foreign_key(
                    _fk_name(column, referred),
                    referred,
                    [column],
                    ["id"],
                    ondelete="CASCADE",
                )
    else:
        for column, referred, _ in TARGETS:
            op.add_column("activity", sa.Column(column, sa.Uuid(), nullable=True))
            op.create_foreign_key(
                f"activity_{column}_fkey",
                "activity",
                referred,
                [column],
                ["id"],
                ondelete="CASCADE",
            )

    # An entry pointing at something already deleted is exactly the defect this
    # revision closes; there is nothing to carry over, and a foreign key would
    # refuse the row anyway. Deleting first is what lets the backfill hold.
    for column, referred, target_type in TARGETS:
        op.execute(
            sa.text(
                f"DELETE FROM activity WHERE target_type = '{target_type}' "  # noqa: S608
                f"AND target_id NOT IN (SELECT id FROM {referred})"
            )
        )
        op.execute(
            sa.text(
                f"UPDATE activity SET {column} = target_id "  # noqa: S608
                f"WHERE target_type = '{target_type}'"
            )
        )

    if sqlite:
        with op.batch_alter_table("activity") as batch_op:
            batch_op.drop_column("target_type")
            batch_op.drop_column("target_id")
            batch_op.create_check_constraint(CHECK_NAME, CHECK)

        return

    op.drop_column("activity", "target_type")
    op.drop_column("activity", "target_id")
    op.create_check_constraint(CHECK_NAME, "activity", CHECK)


def downgrade() -> None:
    bind = op.get_bind()
    sqlite = bind.dialect.name == "sqlite"

    if sqlite:
        with op.batch_alter_table("activity") as batch_op:
            batch_op.drop_constraint(CHECK_NAME, type_="check")
            batch_op.add_column(sa.Column("target_type", sa.String(12), nullable=True))
            batch_op.add_column(sa.Column("target_id", sa.CHAR(32), nullable=True))
    else:
        op.drop_constraint(CHECK_NAME, "activity", type_="check")
        op.add_column(
            "activity", sa.Column("target_type", sa.String(12), nullable=True)
        )
        op.add_column("activity", sa.Column("target_id", sa.Uuid(), nullable=True))

    for column, _, target_type in TARGETS:
        op.execute(
            sa.text(
                f"UPDATE activity SET target_type = '{target_type}', "  # noqa: S608
                f"target_id = {column} WHERE {column} IS NOT NULL"
            )
        )

    if sqlite:
        with op.batch_alter_table("activity") as batch_op:
            for column, referred, _ in TARGETS:
                batch_op.drop_constraint(_fk_name(column, referred), type_="foreignkey")
                batch_op.drop_column(column)

        return

    for column, _, _ in TARGETS:
        op.drop_constraint(f"activity_{column}_fkey", "activity", type_="foreignkey")
        op.drop_column("activity", column)
