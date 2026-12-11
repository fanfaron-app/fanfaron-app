"""keep the invoices Mollie issues

Revision ID: c5e8a1d3f027
Revises: b4d94f2d48c1
Create Date: 2026-12-07 15:00:00.000000

The invoices and credit notes Mollie issues, kept ten years with their PDF.
The billing profile gets what Mollie needs to issue them: the first and the
family name of a person who pays, and the address the invoices go to.
"""

from collections.abc import Sequence

import sqlalchemy as sa
import sqlmodel
from alembic import op

import fanfaron.models.types

# revision identifiers, used by Alembic.
revision: str = "c5e8a1d3f027"
down_revision: str | None = "b4d94f2d48c1"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INVOICES = "kind = 'INVOICE'"


def upgrade() -> None:
    with op.batch_alter_table("billing_profile", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("given_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("family_name", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )
        batch_op.add_column(
            sa.Column("email", sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        )

    op.create_table(
        "invoice",
        sa.Column("created_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("updated_at", fanfaron.models.types.TZDateTime(), nullable=False),
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum("INVOICE", "CREDIT_NOTE", name="invoicekind"),
            nullable=False,
        ),
        sa.Column("fanfare_id", sa.Uuid(), nullable=True),
        sa.Column("band_name", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("payment_id", sa.Uuid(), nullable=True),
        sa.Column(
            "mollie_invoice_id", sqlmodel.sql.sqltypes.AutoString(), nullable=True
        ),
        sa.Column("number", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("issued_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.Column("amount_cents", sa.Integer(), nullable=False),
        sa.Column("pdf_key", sqlmodel.sql.sqltypes.AutoString(), nullable=True),
        sa.Column("cancelled_at", fanfaron.models.types.TZDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["fanfare_id"], ["fanfare.id"], ondelete="SET NULL"),
        sa.ForeignKeyConstraint(["payment_id"], ["payment.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("mollie_invoice_id"),
    )
    with op.batch_alter_table("invoice", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_invoice_fanfare_id"), ["fanfare_id"], unique=False
        )
        batch_op.create_index(
            "uq_invoice_payment",
            ["payment_id"],
            unique=True,
            postgresql_where=sa.text(INVOICES),
            sqlite_where=sa.text(INVOICES),
        )


def downgrade() -> None:
    with op.batch_alter_table("invoice", schema=None) as batch_op:
        batch_op.drop_index(
            "uq_invoice_payment",
            postgresql_where=sa.text(INVOICES),
            sqlite_where=sa.text(INVOICES),
        )
        batch_op.drop_index(batch_op.f("ix_invoice_fanfare_id"))

    op.drop_table("invoice")
    sa.Enum(name="invoicekind").drop(op.get_bind(), checkfirst=True)
    with op.batch_alter_table("billing_profile", schema=None) as batch_op:
        batch_op.drop_column("email")
        batch_op.drop_column("family_name")
        batch_op.drop_column("given_name")
