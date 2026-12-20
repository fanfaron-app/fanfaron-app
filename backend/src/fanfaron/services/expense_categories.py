"""The categories of expense a band reimburses, and what a claim reads as."""

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.database import get_or_404
from fanfaron.i18n import Msg
from fanfaron.models import Expense, ExpenseCategory

# What a new band starts with: travel, and drinks and food, both reimbursed in
# full. The board renames, adds and removes categories from there.
DEFAULT_CATEGORIES = (
    Msg("Travel"),
    Msg("Drinks and food"),
)

NO_CATEGORY = Msg("No category")
NO_EVENT_LABEL = Msg("No event")


def add_default_categories(
    session: AsyncSession, fanfare_id: UUID, locale: str
) -> None:
    """Give a new band its default categories, named in its creator's language."""
    for name in DEFAULT_CATEGORIES:
        session.add(ExpenseCategory(fanfare_id=fanfare_id, name=name.render(locale)))


def expense_label(expense: Expense) -> str:
    """What a claim reads as, without a word of the interface: its category, or
    nothing."""
    return expense.category.name if expense.category else ""


async def band_category(
    session: AsyncSession, fanfare_id: UUID, category_id: UUID
) -> ExpenseCategory:
    """One of the band's categories, or a 404."""
    return await get_or_404(
        session,
        select(ExpenseCategory).where(
            ExpenseCategory.id == category_id,
            ExpenseCategory.fanfare_id == fanfare_id,
        ),
        "Category",
    )
