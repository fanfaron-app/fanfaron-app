"""clear the description of expense claims

Revision ID: 57ffff147d7e
Revises: 9115c6cddcee
Create Date: 2026-11-20 07:39:37.844462

A claim now says what it is with its category, and anything more with its
details. The descriptions of the claims filed before go: the band decided not
to keep them.

The column itself stays for now. The deploy migrates before it restarts the
backend, so the backend still running reads it, and so would a rollback to the
previous image. A later release drops it.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "57ffff147d7e"
down_revision: str | None = "9115c6cddcee"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    expense = sa.table("expense", sa.column("description", sa.String()))
    op.execute(expense.update().values(description=None))


def downgrade() -> None:
    # The texts are gone for good: there is nothing to put back.
    pass
