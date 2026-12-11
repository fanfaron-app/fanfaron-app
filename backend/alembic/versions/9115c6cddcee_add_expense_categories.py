"""add expense categories

Revision ID: 9115c6cddcee
Revises: a3f9c1d7e2b4
Create Date: 2026-11-19 20:05:04.093185

A band sorts its claims into categories, each with the share it usually
reimburses. Every band starts with « Déplacements », reimbursed in full: the
bands in production are French-speaking. A claim names its category and may
leave the description out, which becomes optional.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from uuid import uuid7

import sqlalchemy as sa
import sqlmodel
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "9115c6cddcee"
down_revision: str | None = "a3f9c1d7e2b4"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

FOREIGN_KEY = "fk_expense_category_id_expense_category"


def upgrade() -> None:
    op.create_table(
        "expense_category",
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=False),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(length=80), nullable=False),
        sa.Column("rate", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("expense_category", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_expense_category_fanfare_id"), ["fanfare_id"], unique=False
        )

    with op.batch_alter_table("expense", schema=None) as batch_op:
        batch_op.add_column(sa.Column("category_id", sa.Uuid(), nullable=True))
        batch_op.alter_column(
            "description", existing_type=sa.VARCHAR(length=500), nullable=True
        )
        batch_op.create_index(
            batch_op.f("ix_expense_category_id"), ["category_id"], unique=False
        )
        batch_op.create_foreign_key(
            FOREIGN_KEY,
            "expense_category",
            ["category_id"],
            ["id"],
            ondelete="SET NULL",
        )

    # Every band starts with the travel category. Dates are stored as naive
    # UTC.
    now = datetime.now(UTC).replace(tzinfo=None)
    fanfare = sa.table("fanfare", sa.column("id", sa.Uuid()))
    category = sa.table(
        "expense_category",
        sa.column("id", sa.Uuid()),
        sa.column("fanfare_id", sa.Uuid()),
        sa.column("name", sa.String()),
        sa.column("rate", sa.Integer()),
        sa.column("created_at", sa.DateTime()),
        sa.column("updated_at", sa.DateTime()),
    )
    fanfare_ids = op.get_bind().execute(sa.select(fanfare.c.id)).scalars().all()
    if fanfare_ids:
        op.bulk_insert(
            category,
            [
                {
                    "id": uuid7(),
                    "fanfare_id": fanfare_id,
                    "name": "Déplacements",
                    "rate": 100,
                    "created_at": now,
                    "updated_at": now,
                }
                for fanfare_id in fanfare_ids
            ],
        )


def downgrade() -> None:
    # A claim filed without a description reads as its category: it keeps
    # that name, the column becoming required again.
    expense = sa.table(
        "expense",
        sa.column("description", sa.String()),
        sa.column("category_id", sa.Uuid()),
    )
    category = sa.table(
        "expense_category", sa.column("id", sa.Uuid()), sa.column("name", sa.String())
    )
    name = (
        sa.select(category.c.name)
        .where(category.c.id == expense.c.category_id)
        .scalar_subquery()
    )
    op.execute(
        expense.update()
        .where(expense.c.description.is_(None))
        .values(description=sa.func.coalesce(name, ""))
    )
    with op.batch_alter_table("expense", schema=None) as batch_op:
        batch_op.drop_constraint(FOREIGN_KEY, type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_expense_category_id"))
        batch_op.alter_column(
            "description", existing_type=sa.VARCHAR(length=500), nullable=False
        )
        batch_op.drop_column("category_id")

    with op.batch_alter_table("expense_category", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_expense_category_fanfare_id"))

    op.drop_table("expense_category")
