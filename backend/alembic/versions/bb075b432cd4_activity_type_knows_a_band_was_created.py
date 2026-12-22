"""add FANFARE_CREATED to the activitytype enum

Revision ID: bb075b432cd4
Revises: 4bc5b429ce00
Create Date: 2026-11-05 23:05:00.000000

"""

from collections.abc import Sequence

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "bb075b432cd4"
down_revision: str | None = "4bc5b429ce00"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


# `ActivityType.FANFARE_CREATED` was added to the model without a migration.
# Autogenerate does not compare enum values, so `alembic check` stayed green,
# and SQLite stores the enum as VARCHAR, so the tests did too. On PostgreSQL
# every band creation failed with "invalid input value for enum activitytype".


def upgrade() -> None:
    """Add the missing value, in the position the model declares it."""
    if op.get_bind().dialect.name != "postgresql":
        return

    # Committed on its own: a value added inside a transaction cannot be used
    # until that transaction commits, and `upgrade head` runs every pending
    # migration in a single one.
    with op.get_context().autocommit_block():
        op.execute(
            "ALTER TYPE activitytype ADD VALUE IF NOT EXISTS 'FANFARE_CREATED' BEFORE 'EVENT_CREATED'"
        )


def downgrade() -> None:
    """Keep the value: PostgreSQL cannot drop a value from an enum type."""
