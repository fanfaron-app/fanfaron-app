from uuid import UUID

from fastapi import APIRouter, Depends, status
from pydantic import Field
from sqlalchemy import func
from sqlmodel import col, select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import ExpenseCategory
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    DbSession,
    RequestModel,
    require_board,
    require_feature,
)
from fanfaron.schemas import DocModel
from fanfaron.services.expense_categories import band_category

router = APIRouter(
    prefix="/api/fanfare/{slug}",
    tags=["expenses"],
    dependencies=[Depends(require_feature("expenses"))],
)


class ExpenseCategoryForm(RequestModel):
    """A category as the board sets it."""

    name: str = Field(min_length=1, max_length=80)
    rate: int = Field(ge=0, le=100)
    """The share of a claim reimbursed by default, as a whole percentage."""


class ExpenseCategoryResponse(DocModel):
    """A category of expense and the share it usually reimburses."""

    id: UUID
    name: str
    rate: int
    """A whole percentage. It only starts the reimbursed amount: the board
    adjusts it before deciding."""


def serialize_category(category: ExpenseCategory) -> ExpenseCategoryResponse:
    """Serialize a category."""
    return ExpenseCategoryResponse(
        id=category.id, name=category.name, rate=category.rate
    )


async def _check_name_free(
    session: DbSession, fanfare_id: UUID, name: str, own_id: UUID | None = None
) -> None:
    """Refuse a name another category of the band already has, case aside.

    Compared here rather than in SQL: SQLite's lower() leaves accented letters
    alone, so « Éclairage » and « éclairage » would both pass. A band has a
    handful of categories.
    """
    result = await session.execute(
        select(ExpenseCategory.id, ExpenseCategory.name).where(
            ExpenseCategory.fanfare_id == fanfare_id
        )
    )
    wanted = name.casefold()
    if any(
        other_id != own_id and other_name.casefold() == wanted
        for other_id, other_name in result.all()
    ):
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            code=ErrorCode.EXPENSE_CATEGORY_NAME_TAKEN,
            detail="Another category has this name",
        )


def _clean_name(form: ExpenseCategoryForm) -> str:
    """The name without its surrounding spaces, which may leave nothing."""
    name = form.name.strip()
    if not name:
        raise ApiError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code=ErrorCode.NAME_REQUIRED,
            detail="Name cannot be empty",
        )

    return name


@router.get(
    "/expense-categories",
    summary="List the band's expense categories",
    responses={401: {"description": "Not authenticated"}},
)
async def list_expense_categories(
    fanfare: BandFanfare,
    _musician: BandMusician,
    session: DbSession,
) -> list[ExpenseCategoryResponse]:
    """The band's categories, by name: every member files claims under them."""
    result = await session.execute(
        select(ExpenseCategory)
        .where(ExpenseCategory.fanfare_id == fanfare.id)
        .order_by(func.lower(col(ExpenseCategory.name)))
    )
    return [serialize_category(c) for c in result.scalars().all()]


@router.post(
    "/expense-categories",
    summary="Add an expense category",
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        409: {"description": "Another category has this name"},
    },
    dependencies=[Depends(require_board)],
)
async def create_expense_category(
    body: ExpenseCategoryForm,
    fanfare: BandFanfare,
    session: DbSession,
) -> ExpenseCategoryResponse:
    """Add a category to the band (board only)."""
    name = _clean_name(body)
    await _check_name_free(session, fanfare.id, name)
    category = ExpenseCategory(fanfare_id=fanfare.id, name=name, rate=body.rate)
    session.add(category)
    await session.commit()
    return serialize_category(category)


@router.patch(
    "/expense-categories/{category_id}",
    summary="Rename an expense category or change its share",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Category not found"},
        409: {"description": "Another category has this name"},
    },
    dependencies=[Depends(require_board)],
)
async def update_expense_category(
    category_id: UUID,
    body: ExpenseCategoryForm,
    fanfare: BandFanfare,
    session: DbSession,
) -> ExpenseCategoryResponse:
    """Change a category (board only). Claims already reimbursed keep their
    amount: the share only starts the next reimbursements."""
    category = await band_category(session, fanfare.id, category_id)
    name = _clean_name(body)
    await _check_name_free(session, fanfare.id, name, category.id)
    category.name = name
    category.rate = body.rate
    session.add(category)
    await session.commit()
    return serialize_category(category)


@router.delete(
    "/expense-categories/{category_id}",
    summary="Remove an expense category",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Category not found"},
    },
    dependencies=[Depends(require_board)],
)
async def delete_expense_category(
    category_id: UUID,
    fanfare: BandFanfare,
    session: DbSession,
) -> None:
    """Remove a category (board only). Its claims are left without one, by
    the foreign key's ON DELETE SET NULL."""
    category = await band_category(session, fanfare.id, category_id)
    await session.delete(category)
    await session.commit()
