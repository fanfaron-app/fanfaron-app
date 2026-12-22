"""add EVENT_HELD to the activitytype enum

Revision ID: e5b8d1f3a7c2
Revises: d4a7c2e9b1f3
Create Date: 2026-11-17 21:00:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "e5b8d1f3a7c2"
down_revision: str | None = "d4a7c2e9b1f3"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    """Add the value, last, as the model declares it."""
    if op.get_bind().dialect.name != "postgresql":
        return

    # Committed on its own: a value added inside a transaction cannot be used
    # until that transaction commits, and `upgrade head` runs every pending
    # migration in a single one.
    with op.get_context().autocommit_block():
        op.execute(
            "ALTER TYPE activitytype ADD VALUE IF NOT EXISTS 'EVENT_HELD' AFTER 'BOARD_REVOKED'"
        )


def downgrade() -> None:
    """Keep the value: PostgreSQL cannot drop a value from an enum type."""
