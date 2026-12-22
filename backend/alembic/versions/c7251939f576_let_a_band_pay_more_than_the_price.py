"""let a band pay more than the price

Revision ID: c7251939f576
Revises: fc942cacf31a
Create Date: 2026-12-09 12:00:00.000000

The amounts a board chose to pay for each period, the part of each payment
above the price, and the e-mail that tells of a new amount.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "c7251939f576"
down_revision: str | None = "fc942cacf31a"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "subscription_amount",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("subscription_id", sa.Uuid(), nullable=False),
        sa.Column("total_cents", sa.Integer(), nullable=True),
        sa.Column("effective_on", sa.Date(), nullable=False),
        sa.Column("set_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("set_by_user_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["subscription.id"], ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(["set_by_user_id"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_subscription_amount_subscription_id"),
        "subscription_amount",
        ["subscription_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_subscription_amount_set_by_user_id"),
        "subscription_amount",
        ["set_by_user_id"],
        unique=False,
    )
    with op.batch_alter_table("payment") as batch_op:
        batch_op.add_column(
            sa.Column("support_cents", sa.Integer(), server_default="0", nullable=False)
        )

    if op.get_bind().dialect.name != "postgresql":
        return

    # Committed on its own: a value added inside a transaction cannot be used
    # until that transaction commits, and `upgrade head` runs every pending
    # migration in a single one.
    with op.get_context().autocommit_block():
        op.execute(
            "ALTER TYPE noticekind ADD VALUE IF NOT EXISTS 'NEW_AMOUNT' AFTER 'NEW_PRICE'"
        )


def downgrade() -> None:
    """Keep the enum value: PostgreSQL cannot drop a value from an enum type."""
    with op.batch_alter_table("payment") as batch_op:
        batch_op.drop_column("support_cents")

    op.drop_index(
        op.f("ix_subscription_amount_set_by_user_id"), table_name="subscription_amount"
    )
    op.drop_index(
        op.f("ix_subscription_amount_subscription_id"),
        table_name="subscription_amount",
    )
    op.drop_table("subscription_amount")
