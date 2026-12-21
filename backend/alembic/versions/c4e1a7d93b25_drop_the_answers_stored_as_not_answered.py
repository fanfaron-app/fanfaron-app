"""drop the answers stored as not answered

Revision ID: c4e1a7d93b25
Revises: adc23c0bb365
Create Date: 2026-12-21

A row in `attendance` counts as an answer, whatever its status. Taking one's
own answer back in the attendance table used to store a row with the status
NOT_ANSWERED instead of removing it, so the unanswered badge missed the event.
The app now removes the row. The rows left by the old behaviour go too, with
the comment or the instrument some of them still hold: the app already showed
them as no answer.
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = "c4e1a7d93b25"
down_revision: str | None = "adc23c0bb365"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    # A literal, not a bound string: PostgreSQL stores the status as an enum,
    # and refuses to compare it with a VARCHAR parameter.
    op.execute(sa.text("DELETE FROM attendance WHERE status = 'NOT_ANSWERED'"))


def downgrade() -> None:
    # The rows and what they held are gone for good: there is nothing to put
    # back.
    pass
