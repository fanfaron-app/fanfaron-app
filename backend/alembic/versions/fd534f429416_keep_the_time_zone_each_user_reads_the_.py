"""keep the time zone each user reads the app in

Revision ID: fd534f429416
Revises: c9807e5e6f1c
Create Date: 2026-11-20 23:50:12.161518

Notifications give the day of an event. A timed event late in the evening
falls on another day in another time zone, so the server needs the reader's.
The app reports it, as it reports the language. Null until it does.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "fd534f429416"
down_revision: str | None = "c9807e5e6f1c"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.add_column(sa.Column("timezone", sa.String(length=64), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("user", schema=None) as batch_op:
        batch_op.drop_column("timezone")
