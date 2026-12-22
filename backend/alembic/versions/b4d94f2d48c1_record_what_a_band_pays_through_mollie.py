"""record what a band pays through Mollie

Revision ID: b4d94f2d48c1
Revises: e7c3a9f2b614
Create Date: 2026-12-03 19:54:25.631806

The name and address on a band's invoices, the sales terms accepted, the card
or direct debit mandates, the prices, the subscription and each payment. A
subscription and a year paid by bank transfer cover the band through two new
kinds of band cover. Nothing is billed yet: the tables stay empty until the
payment opens.
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op
from sqlalchemy.dialects import postgresql

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "b4d94f2d48c1"
down_revision: str | None = "e7c3a9f2b614"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

SUBSCRIPTION_KEY = "fk_band_cover_subscription_id_subscription"
PAYMENT_KEY = "fk_band_cover_payment_id_payment"
# The payments that may still go through or went through.
LIVE = "status NOT IN ('FAILED', 'CANCELED', 'EXPIRED')"
RECURRING_LIVE = f"kind = 'RECURRING' AND {LIVE}"
NEW_TYPES = (
    "customerkind",
    "mandatemethod",
    "mandatestatus",
    "rhythm",
    "subscriptionstatus",
    "endreason",
    "paymentkind",
    "paymentmethod",
    "paymentstatus",
)


def _add_cover_sources() -> None:
    """Add the two cover sources, after GIFT, as the model declares them.

    On SQLite the column is a plain VARCHAR, so there is nothing to change.
    """
    if op.get_bind().dialect.name != "postgresql":
        return

    # Committed on their own: a value added inside a transaction cannot be used
    # until that transaction commits, and `upgrade head` runs every pending
    # migration in a single one.
    with op.get_context().autocommit_block():
        op.execute(
            "ALTER TYPE coversource ADD VALUE IF NOT EXISTS 'SUBSCRIPTION' AFTER 'GIFT'"
        )
        op.execute(
            "ALTER TYPE coversource ADD VALUE IF NOT EXISTS 'TRANSFER' AFTER 'SUBSCRIPTION'"
        )


def upgrade() -> None:
    _add_cover_sources()
    op.create_table(
        "billing_profile",
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=False),
        sa.Column(
            "mollie_customer_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column(
            "customer_kind",
            sa.Enum("ORGANIZATION", "PERSON", name="customerkind"),
            nullable=False,
        ),
        sa.Column("name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("street", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("postal_code", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("city", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("country", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "organization_number", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("fanfare_id"),
        sa.UniqueConstraint("mollie_customer_id"),
    )
    op.create_table(
        "mandate",
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=True),
        sa.Column(
            "mollie_mandate_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.Column(
            "mollie_customer_id", sqlmodel.sql.sqltypes.AutoString(), nullable=False
        ),
        sa.Column(
            "method",
            sa.Enum("CARD", "DIRECT_DEBIT", name="mandatemethod"),
            nullable=False,
        ),
        sa.Column(
            "status", sa.Enum("VALID", "REVOKED", name="mandatestatus"), nullable=False
        ),
        sa.Column("signed_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("signed_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("ip", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("revoked_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.Column("last_used_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.Column("reference", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("holder_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("iban_last4", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column(
            "mandate_text_version", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column("card_last4", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("card_expires_on", sa.Date(), nullable=True),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["signed_by_user_id"], ["user.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mollie_mandate_id"),
        sa.UniqueConstraint("reference"),
    )
    with op.batch_alter_table("mandate", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_mandate_fanfare_id"), ["fanfare_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_mandate_signed_by_user_id"),
            ["signed_by_user_id"],
            unique=False,
        )

    op.create_table(
        "terms_acceptance",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=True),
        sa.Column("user_id", sa.Uuid(), nullable=True),
        sa.Column("terms_version", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("immediate_start", sa.Boolean(), nullable=False),
        sa.Column("ip", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["user_id"], ["user.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("terms_acceptance", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_terms_acceptance_fanfare_id"), ["fanfare_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_terms_acceptance_user_id"), ["user_id"], unique=False
        )

    op.create_table(
        "subscription",
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=True),
        sa.Column("band_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "rhythm", sa.Enum("MONTHLY", "YEARLY", name="rhythm"), nullable=False
        ),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("anchor_day", sa.Integer(), nullable=False),
        sa.Column("next_due_on", sa.Date(), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "PENDING", "ACTIVE", "PAST_DUE", "ENDED", name="subscriptionstatus"
            ),
            nullable=False,
        ),
        sa.Column("past_due_on", sa.Date(), nullable=True),
        sa.Column("cancelled_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.Column("ended_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.Column(
            "end_reason",
            sa.Enum(
                "CANCELLED",
                "REFUNDED",
                "LAPSED",
                "PAYER_DELETED",
                "BAND_DELETED",
                "ABANDONED",
                name="endreason",
            ),
            nullable=True,
        ),
        sa.Column("mandate_id", sa.Uuid(), nullable=True),
        sa.Column("payer_user_id", sa.Uuid(), nullable=True),
        sa.Column("terms_acceptance_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["mandate_id"], ["mandate.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["payer_user_id"], ["user.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["terms_acceptance_id"], ["terms_acceptance.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("subscription", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_subscription_fanfare_id"), ["fanfare_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_subscription_mandate_id"), ["mandate_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_subscription_payer_user_id"), ["payer_user_id"], unique=False
        )
        batch_op.create_index(
            "uq_subscription_open_per_band",
            ["fanfare_id"],
            unique=True,
            postgresql_where=sa.text("status != 'ENDED'"),
            sqlite_where=sa.text("status != 'ENDED'"),
        )

    op.create_table(
        "price",
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "rhythm",
            # Made with the subscription table just above.
            postgresql.ENUM("MONTHLY", "YEARLY", name="rhythm", create_type=False),
            nullable=False,
        ),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("effective_on", sa.Date(), nullable=False),
        sa.Column("announced_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("rhythm", "effective_on", name="uq_price_rhythm_day"),
    )
    op.create_table(
        "payment",
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("fanfare_id", sa.Uuid(), nullable=True),
        sa.Column("subscription_id", sa.Uuid(), nullable=True),
        sa.Column("mandate_id", sa.Uuid(), nullable=True),
        sa.Column("band_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column(
            "mollie_payment_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column(
            "kind",
            sa.Enum(
                "VERIFICATION",
                "FIRST",
                "RECURRING",
                "AMOUNT_DUE",
                "TRANSFER_YEAR",
                name="paymentkind",
            ),
            nullable=False,
        ),
        sa.Column(
            "method",
            sa.Enum("CARD", "DIRECT_DEBIT", "BANK_TRANSFER", name="paymentmethod"),
            nullable=False,
        ),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=True),
        sa.Column("period_end", sa.Date(), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "CREATING",
                "OPEN",
                "PENDING",
                "AUTHORIZED",
                "PAID",
                "FAILED",
                "CANCELED",
                "EXPIRED",
                name="paymentstatus",
            ),
            nullable=False,
        ),
        sa.Column("failure_reason", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("paid_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.Column("failed_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.Column("charged_back_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.Column("refunded_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.Column("initiated_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("terms_acceptance_id", sa.Uuid(), nullable=True),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["initiated_by_user_id"], ["user.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(["mandate_id"], ["mandate.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(
            ["subscription_id"], ["subscription.id"], ondelete="SET NULL"
        ),
        sa.ForeignKeyConstraint(
            ["terms_acceptance_id"], ["terms_acceptance.id"], ondelete="SET NULL"
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mollie_payment_id"),
    )
    with op.batch_alter_table("payment", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_payment_fanfare_id"), ["fanfare_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_payment_initiated_by_user_id"),
            ["initiated_by_user_id"],
            unique=False,
        )
        batch_op.create_index(
            batch_op.f("ix_payment_mandate_id"), ["mandate_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_payment_subscription_id"), ["subscription_id"], unique=False
        )
        batch_op.create_index(
            "uq_payment_subscription_period",
            ["subscription_id", "period_start"],
            unique=True,
            postgresql_where=sa.text(RECURRING_LIVE),
            sqlite_where=sa.text(RECURRING_LIVE),
        )

    with op.batch_alter_table("band_cover", schema=None) as batch_op:
        batch_op.add_column(sa.Column("subscription_id", sa.Uuid(), nullable=True))
        batch_op.add_column(sa.Column("payment_id", sa.Uuid(), nullable=True))
        if op.get_bind().dialect.name != "postgresql":
            # SQLite stores the enum as a VARCHAR as long as its longest value.
            batch_op.alter_column(
                "source",
                existing_type=sa.VARCHAR(length=4),
                type_=sa.Enum("GIFT", "SUBSCRIPTION", "TRANSFER", name="coversource"),
                existing_nullable=False,
            )

        batch_op.create_index(
            batch_op.f("ix_band_cover_payment_id"), ["payment_id"], unique=False
        )
        batch_op.create_index(
            batch_op.f("ix_band_cover_subscription_id"),
            ["subscription_id"],
            unique=False,
        )
        batch_op.create_foreign_key(
            PAYMENT_KEY, "payment", ["payment_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_foreign_key(
            SUBSCRIPTION_KEY,
            "subscription",
            ["subscription_id"],
            ["id"],
            ondelete="SET NULL",
        )


def downgrade() -> None:
    """Drop the tables and their types. The two cover sources stay: PostgreSQL
    cannot drop a value from an enum type."""
    with op.batch_alter_table("band_cover", schema=None) as batch_op:
        batch_op.drop_constraint(SUBSCRIPTION_KEY, type_="foreignkey")
        batch_op.drop_constraint(PAYMENT_KEY, type_="foreignkey")
        batch_op.drop_index(batch_op.f("ix_band_cover_subscription_id"))
        batch_op.drop_index(batch_op.f("ix_band_cover_payment_id"))
        batch_op.drop_column("payment_id")
        batch_op.drop_column("subscription_id")

    with op.batch_alter_table("payment", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_payment_subscription_period",
            postgresql_where=sa.text(RECURRING_LIVE),
            sqlite_where=sa.text(RECURRING_LIVE),
        )
        batch_op.drop_index(batch_op.f("ix_payment_subscription_id"))
        batch_op.drop_index(batch_op.f("ix_payment_mandate_id"))
        batch_op.drop_index(batch_op.f("ix_payment_initiated_by_user_id"))
        batch_op.drop_index(batch_op.f("ix_payment_fanfare_id"))

    op.drop_table("payment")
    op.drop_table("price")
    with op.batch_alter_table("subscription", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_subscription_open_per_band",
            postgresql_where=sa.text("status != 'ENDED'"),
            sqlite_where=sa.text("status != 'ENDED'"),
        )
        batch_op.drop_index(batch_op.f("ix_subscription_payer_user_id"))
        batch_op.drop_index(batch_op.f("ix_subscription_mandate_id"))
        batch_op.drop_index(batch_op.f("ix_subscription_fanfare_id"))

    op.drop_table("subscription")
    with op.batch_alter_table("terms_acceptance", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_terms_acceptance_user_id"))
        batch_op.drop_index(batch_op.f("ix_terms_acceptance_fanfare_id"))

    op.drop_table("terms_acceptance")
    with op.batch_alter_table("mandate", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_mandate_signed_by_user_id"))
        batch_op.drop_index(batch_op.f("ix_mandate_fanfare_id"))

    op.drop_table("mandate")
    op.drop_table("billing_profile")
    for name in NEW_TYPES:
        sa.Enum(name=name).drop(op.get_bind(), checkfirst=True)
