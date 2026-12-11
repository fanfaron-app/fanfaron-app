"""billing notices

Revision ID: d7f2b9e4a1c3
Revises: c5e8a1d3f027
Create Date: 2026-12-07 21:00:00.000000

The billing e-mails to the board and the person who pays, one row per notice,
so that none goes twice and a failed one goes again.
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "d7f2b9e4a1c3"
down_revision: str | None = "c5e8a1d3f027"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "billing_notice",
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("subscription_id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "SUBSCRIBED",
                "MEANS_CHANGED",
                "NEXT_PAYMENT",
                "RENEWAL",
                "PAYMENT_FAILED",
                "CANCELLED",
                "NEW_PRICE",
                name="noticekind",
            ),
            nullable=False,
        ),
        sa.Column("about", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("due_on", sa.Date(), nullable=True),
        sa.Column("amount_cents", sa.Integer(), nullable=True),
        sa.Column("reached", sa.JSON(), nullable=False),
        sa.Column("sent_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["subscription.id"], ondelete="CASCADE"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "subscription_id", "kind", "about", name="uq_billing_notice_about"
        ),
    )


def downgrade() -> None:
    op.drop_table("billing_notice")
    sa.Enum(name="noticekind").drop(op.get_bind(), checkfirst=True)
