"""scope otp codes to a purpose

Revision ID: 1755af41eb8a
Revises: 573152799af5
Create Date: 2026-08-12 10:23:20.443450

"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "1755af41eb8a"
down_revision: str | None = "573152799af5"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

otp_purpose = sa.Enum("LOGIN", "IDENTITY", name="otppurpose")


def upgrade() -> None:
    # Codes already in flight cannot be classified after the fact, and they are
    # worth five minutes each: dropping them costs their owner a click on
    # "resend" and spares the column a server default nobody should lean on.
    op.execute(sa.text("DELETE FROM otp_code"))

    # Unlike create_table, add_column does not emit the CREATE TYPE that
    # PostgreSQL needs first. No-op on SQLite, which has no native enum.
    otp_purpose.create(op.get_bind(), checkfirst=True)
    with op.batch_alter_table("otp_code") as batch_op:
        batch_op.add_column(sa.Column("purpose", otp_purpose, nullable=False))


def downgrade() -> None:
    with op.batch_alter_table("otp_code") as batch_op:
        batch_op.drop_column("purpose")

    otp_purpose.drop(op.get_bind(), checkfirst=True)
