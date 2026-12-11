"""Sums over claims that the board's directories show, per musician or event."""

from typing import Any

from sqlalchemy import BigInteger, ColumnElement, case, cast, func
from sqlmodel import col

from fanfaron.models import Expense, ExpenseCategory, ExpenseStatus


def with_category(stmt: Any) -> Any:
    """Join each claim to its category, if it has one, for `pending_due`."""
    return stmt.outerjoin(
        ExpenseCategory, col(ExpenseCategory.id) == col(Expense.category_id)
    )


def _is_pending() -> ColumnElement[bool]:
    """Whether the claim still waits for a decision."""
    return col(Expense.status) == ExpenseStatus.PENDING


def pending_count() -> ColumnElement[int]:
    """How many claims wait for a decision."""
    return func.coalesce(func.sum(case((_is_pending(), 1), else_=0)), 0)


def pending_total() -> ColumnElement[int]:
    """What the pending claims come to as spent, in cents."""
    return func.coalesce(
        func.sum(case((_is_pending(), col(Expense.amount)), else_=0)), 0
    )


def pending_due() -> ColumnElement[int]:
    """What the pending claims come to at their category's share, in cents.

    A claim without a category counts in full. Integer arithmetic rounds half
    up, as the app does when it fills in the amount to reimburse; a float would
    round differently from one database to the other.
    """
    rate = func.coalesce(ExpenseCategory.rate, 100)
    # In 64 bits: on PostgreSQL an amount times a rate would overflow 32-bit
    # integers past about 214,000 €.
    share = (cast(col(Expense.amount), BigInteger) * rate + 50) // 100
    return func.coalesce(func.sum(case((_is_pending(), share), else_=0)), 0)


def reimbursed_total() -> ColumnElement[int]:
    """What the band paid back on the reimbursed claims, in cents."""
    is_reimbursed = col(Expense.status) == ExpenseStatus.REIMBURSED
    paid = func.coalesce(Expense.reimbursed_amount, 0)
    return func.coalesce(func.sum(case((is_reimbursed, paid), else_=0)), 0)
