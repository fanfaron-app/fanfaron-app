import secrets
from base64 import b64decode, b64encode
from datetime import UTC, date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Form, HTTPException, Query, UploadFile, status
from pydantic import Field, model_validator
from sqlalchemy import func, or_, tuple_
from sqlalchemy.orm import contains_eager, selectinload
from sqlmodel import col, select
from sqlmodel.sql.expression import SelectOfScalar

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Event,
    Expense,
    ExpenseAttachment,
    ExpenseCategory,
    ExpenseStatus,
    Fanfare,
    HeldTopic,
    Musician,
    User,
)
from fanfaron.models.base import EventType
from fanfaron.models.labels import loaded
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    CurrentUser,
    DbSession,
    EmptyFormFields,
    RequestModel,
    require_board,
    require_feature,
)
from fanfaron.routers.expense_categories import (
    ExpenseCategoryResponse,
    serialize_category,
)
from fanfaron.schemas import DocModel
from fanfaron.services import filetype, images
from fanfaron.services.activity import (
    give_expense_activity,
    record_expense_decision,
    record_expense_submitted,
)
from fanfaron.services.attachments import (
    AttachmentResponse,
    read_valid_files,
    serialize_attachment,
)
from fanfaron.services.expense_categories import (
    band_category,
)
from fanfaron.services.expense_sums import (
    pending_count,
    pending_due,
    pending_total,
    reimbursed_total,
    with_category,
)
from fanfaron.services.held_notifications import hold
from fanfaron.services.notifications import settlement
from fanfaron.services.roster import has_left
from fanfaron.services.storage import private_files
from fanfaron.services.storage_quota import ensure_room, received
from fanfaron.services.visibility import display_name, visible_avatar, visible_name
from fanfaron.tasks import schedule_held, send_expenses_settled

router = APIRouter(
    prefix="/api/fanfare/{slug}",
    tags=["expenses"],
    dependencies=[Depends(require_feature("expenses"))],
)

ALLOWED_ATTACHMENT_TYPES = {
    "image/jpeg",
    "image/png",
    "image/webp",
    "image/gif",
    "application/pdf",
}
MAX_ATTACHMENTS_PER_EXPENSE = 10

NO_EVENT = "none"
"""The `event_id` filter value for the claims with no event."""

EventFilter = UUID | Literal["none"] | None


class ReimburseItem(RequestModel):
    id: UUID
    """Expense ID."""

    reimbursed_amount: int = Field(ge=0)
    """Amount to reimburse in cents, from nothing to what was spent."""

    note: str | None = Field(default=None, max_length=2000)
    """What the board says to the musician, if anything."""


class BatchReimburseRequest(RequestModel):
    items: list[ReimburseItem] = Field(min_length=1)
    """The claims to settle, each with its amount and an optional note."""


class ExpenseForm(RequestModel):
    """What a client sends to submit a claim, receipts included."""

    category_id: str | None = Field(default=None)
    """The band category the claim falls under. Empty for none. Left out, an
    edited claim keeps what it had."""

    amount: int = Field(ge=1)
    """Amount in cents. A claim for nothing is not one."""

    event_id: UUID | None = Field(default=None)
    """The event the expense was for. Left out for a purchase outside any
    event."""

    spent_on: date | None = Field(default=None)
    """The day of the purchase. Required with no event, ignored with one."""

    comment: str | None = Field(default=None, max_length=2000)
    """Details: anything the board should know when reviewing it."""

    files: list[UploadFile] = Field(default_factory=list)
    """Receipts to attach."""

    musician_id: UUID | None = Field(default=None)
    """Whom the claim is for, board only. Left out, a new claim is for the one
    who files it, and an edited claim keeps its musician."""

    @model_validator(mode="after")
    def _day_without_event(self) -> "ExpenseForm":
        """A claim with no event needs the day of the purchase. With an event,
        the claim goes by the event's day."""
        if self.event_id is None and self.spent_on is None:
            raise ValueError("A claim with no event needs the day of the purchase")
        if self.event_id is not None:
            self.spent_on = None
        return self


class ExpenseEditForm(ExpenseForm):
    """Editing one: the same, plus the receipts to drop and, for the board,
    the musician to pay back."""

    remove_attachment_ids: list[UUID] = Field(default_factory=list)
    """Receipts to detach and delete."""


class ExpenseResponse(DocModel):
    """A claim, as `_serialize_expense` sends it. Amounts are in cents."""

    id: UUID
    category: ExpenseCategoryResponse | None
    """The band category it falls under, with the share it usually reimburses."""

    amount: int
    comment: str | None
    status: ExpenseStatus
    reimbursed_amount: int | None
    """What the board actually paid back, when it differs from the ask."""

    board_note: str | None
    """What the board said to the musician when it settled the claim."""

    decided_at: datetime | None
    """When the board settled the claim. Null while it is pending."""

    event_id: UUID | None
    """Null for a purchase outside any event."""

    event_name: str | None
    """The event's own name. Null when it has none, or with no event: the client
    then calls it by its type, in the reader's language."""

    event_type: EventType | None
    event_group_name: str | None = None
    """The name of the event's group, when it has one: the client names the
    event after it."""

    event_start_date: datetime | None
    event_all_day: bool
    spent_on: date | None
    """The day of the purchase, for a claim with no event."""

    musician_id: UUID
    musician_name: str
    """Never null: nobody joins a band without setting a name."""

    musician_avatar: str | None
    attachments: list[AttachmentResponse]
    created_at: datetime


class ExpenseByMusicianResponse(DocModel):
    """What one member is still owed, for the board's per-person view."""

    musician_id: UUID
    musician_name: str
    musician_avatar: str | None
    has_left: bool
    """Whether they are gone. A departure does not settle what the band owes, so
    somebody who left is listed for as long as a claim of theirs is pending."""

    pending_count: int
    pending_total: int
    """In cents, like every amount here."""

    pending_due: int
    """What the pending claims come to at their category's share: what the
    board would reimburse as they stand."""


class ExpenseByEventResponse(DocModel):
    """What one event cost, for the board's per-event view. With
    `include_no_event`, the claims with no event make one more row."""

    event_id: UUID | None
    """Null on the row of the claims with no event."""

    event_name: str | None
    """The event's own name. Null when it has none, and on the row of the claims
    with no event: the client then calls it by its type, or "No event", in the
    reader's language."""

    event_type: EventType | None
    event_group_name: str | None = None
    """The name of the event's group, when it has one: the client names the
    event after it."""

    event_start_date: datetime | None
    """Null on the row of the claims with no event."""

    event_all_day: bool
    claim_count: int
    pending_count: int
    """Of those claims, how many are still waiting for a decision. What is left
    over is settled: the board is done with it."""

    person_count: int
    """How many members claimed something, which is not the number of claims."""

    total_cost: int
    pending_due: int
    """What the pending claims come to at their category's share."""

    reimbursed_total: int
    """What the band paid back on the reimbursed claims."""


class ExpenseByMusicianListResponse(DocModel):
    """One page of the per-person view."""

    items: list[ExpenseByMusicianResponse]
    next_offset: int | None
    """Offset of the next page, or null at the end. Offsets rather than a cursor:
    the rows are aggregates, so there is no row identity to resume from."""


class ExpenseByEventListResponse(DocModel):
    """One page of the per-event view."""

    items: list[ExpenseByEventResponse]
    next_offset: int | None


class ExpenseListResponse(DocModel):
    """One page of claims, newest first."""

    items: list[ExpenseResponse]
    next_cursor: str | None


class ExpenseBatchResponse(DocModel):
    """The claims a batch decision was applied to, as they now stand."""

    items: list[ExpenseResponse]


class ExpenseDetailResponse(ExpenseResponse):
    """One claim, plus where it sits in the list it was opened from."""

    previous_id: UUID | None
    """The more recent claim above it, in the same filtered list."""

    next_id: UUID | None


async def _resolve_category(
    session: DbSession, fanfare_id: UUID, raw: str | None
) -> ExpenseCategory | None:
    """The category a form names: none for an empty value, else one of the
    band's, or a 404."""
    if not raw:
        return None
    try:
        category_id = UUID(raw)
    except ValueError as exc:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Category not found",
        ) from exc
    return await band_category(session, fanfare_id, category_id)


async def _check_claimant(
    session: DbSession, fanfare_id: UUID, musician_id: UUID
) -> UUID:
    """Check that the band can pay this musician back, and return their user.

    A pending invitation cannot be paid back: nothing has been agreed to, and
    the claim would put their line in everyone's list. Nor can a member who
    left: the forms do not list them.
    """
    result = await session.execute(
        select(Musician.user_id).where(
            Musician.id == musician_id,
            Musician.fanfare_id == fanfare_id,
            col(Musician.left_at).is_(None),
        )
    )
    user_id = result.scalar_one_or_none()
    if user_id is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Musician not found",
        )
    return user_id


async def _check_event(
    session: DbSession, fanfare_id: UUID, event_id: UUID | None
) -> None:
    """404 unless the event is one of the band's. No event is fine."""
    if event_id is None:
        return
    result = await session.execute(
        select(Event.id).where(Event.id == event_id, Event.fanfare_id == fanfare_id)
    )
    if result.scalar_one_or_none() is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Event not found",
        )


def _serialize_expense(expense: Expense) -> ExpenseResponse:
    """Serialize an expense with related data."""
    event = expense.event

    return ExpenseResponse(
        id=expense.id,
        category=serialize_category(expense.category) if expense.category else None,
        amount=expense.amount,
        comment=expense.comment,
        status=expense.status,
        reimbursed_amount=expense.reimbursed_amount,
        board_note=expense.board_note,
        decided_at=expense.decided_at,
        event_id=expense.event_id,
        event_name=event.name if event else None,
        event_group_name=_group_name(event),
        event_type=EventType(event.event_type) if event and event.event_type else None,
        event_start_date=event.start_date if event else None,
        event_all_day=event.all_day if event else False,
        spent_on=expense.spent_on,
        musician_id=expense.musician_id,
        musician_name=visible_name(expense.musician),
        musician_avatar=visible_avatar(expense.musician),
        # Receipts get no thumbnail drawn.
        attachments=[
            serialize_attachment(a, with_thumbnail=False) for a in expense.attachments
        ],
        created_at=expense.created_at,
    )


async def _save_attachments(
    session: DbSession,
    expense_id: UUID,
    file_contents: list[tuple[str, bytes, str]],
) -> None:
    """Write validated files to disk and add attachment rows to the session."""
    # Every refusal first, then every write. `downscale` answers a decompression
    # bomb with a 400, and raising it mid-pass left the files already written in
    # the bucket with no row that names them: 26 MB a request, invisible to every
    # script here, since all of them start from the rows. Writing before the
    # commit is deliberate — see the note on deletion in `delete_event`, which is
    # the same rule seen from the other side — so what had to change is the
    # interleaving, not the order.
    prepared: list[tuple[str, bytes, str]] = []
    for original_name, content, content_type in file_contents:
        data, ctype = await images.downscale(
            content,
            content_type,
            images.RECEIPT_MAX_EDGE,
            images.RECEIPT_QUALITY,
        )
        prepared.append((original_name, data, ctype))

    for original_name, data, ctype in prepared:
        ext = filetype.extension_for(ctype)
        filename = f"expense-{expense_id}-{secrets.token_hex(4)}{ext}"
        await private_files.save(data, filename)
        session.add(
            ExpenseAttachment(
                expense_id=expense_id,
                filename=filename,
                original_name=original_name or "attachment",
                content_type=ctype,
                size=len(data),
            )
        )


def _expense_query(event_from_join: bool = False) -> SelectOfScalar[Expense]:
    """Build a base query with eager-loaded relationships.

    Callers that outer join event themselves pass `event_from_join` to read it
    off that join. Loading it in a second statement instead leaves a window for
    the event to be deleted in between, since each statement gets its own
    snapshot under READ COMMITTED: the claim would then show neither the event
    nor the day its deletion copies onto the claim.
    """
    event_loader = (
        contains_eager(Expense.event)
        if event_from_join
        else selectinload(Expense.event)
    ).selectinload(Event.group)
    return select(Expense).options(
        selectinload(Expense.musician).selectinload(Musician.user),
        event_loader,
        selectinload(Expense.attachments),
        selectinload(Expense.category),
    )


def _encode_expense_cursor(created_at: datetime, expense_id: UUID) -> str:
    """Encode a cursor from expense sort fields."""
    return b64encode(f"{created_at.isoformat()}|{expense_id}".encode()).decode()


def _decode_expense_cursor(cursor: str) -> tuple[datetime, UUID]:
    """Decode a cursor into expense sort fields."""
    try:
        decoded = b64decode(cursor).decode()
        date_str, id_str = decoded.split("|", 1)
        return datetime.fromisoformat(date_str), UUID(id_str)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid cursor",
        ) from exc


def _parse_expense_statuses(raw: str | None) -> list[ExpenseStatus]:
    """Parse a CSV string of expense statuses, ignoring invalid entries."""
    if not raw:
        return []
    valid = {s.value for s in ExpenseStatus}
    return [
        ExpenseStatus(v)
        for v in (part.strip().upper() for part in raw.split(","))
        if v in valid
    ]


def _event_condition(event_id: EventFilter) -> Any:
    """The claims of one event, or those with no event for `NO_EVENT`."""
    if event_id == NO_EVENT:
        return col(Expense.event_id).is_(None)
    return col(Expense.event_id) == event_id


def _scoped_expense_conditions(
    fanfare_id: UUID,
    musician: Musician,
    event_id: EventFilter,
    musician_id: UUID | None,
    statuses: list[ExpenseStatus],
) -> list[Any]:
    """Build the WHERE conditions shared by the list and neighbor queries.

    Scopes to the fanfare, restricts members to their own claims (ignoring the
    musician filter for them), then applies the optional event/musician/status
    filters.
    """
    conditions: list[Any] = [col(Expense.fanfare_id) == fanfare_id]
    if not musician.is_board:
        conditions.append(Expense.musician_id == musician.id)
    elif musician_id is not None:
        conditions.append(Expense.musician_id == musician_id)
    if event_id is not None:
        conditions.append(_event_condition(event_id))
    if statuses:
        conditions.append(col(Expense.status).in_(statuses))
    return conditions


@router.get(
    "/expenses",
    summary="List expenses",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
    },
)
async def list_expenses(
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    event_id: Annotated[
        EventFilter,
        Query(description='An event, or "none" for the claims with no event.'),
    ] = None,
    musician_id: Annotated[UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    cursor: Annotated[str | None, Query()] = None,
) -> ExpenseListResponse:
    """List expenses with cursor pagination. Board sees all, members their own."""
    conditions = _scoped_expense_conditions(
        fanfare.id,
        musician,
        event_id,
        musician_id,
        _parse_expense_statuses(status_filter),
    )

    stmt = (
        _expense_query(event_from_join=True)
        .outerjoin(Event, col(Expense.event_id) == col(Event.id))
        .where(*conditions)
        .order_by(col(Expense.created_at).desc(), col(Expense.id).desc())
    )

    if cursor:
        cursor_date, cursor_id = _decode_expense_cursor(cursor)
        expense_tuple = tuple_(col(Expense.created_at), col(Expense.id))
        cursor_tuple = (cursor_date, cursor_id)
        stmt = stmt.where(expense_tuple < cursor_tuple)

    stmt = stmt.limit(limit + 1)

    result = await session.execute(stmt)
    all_expenses = list(result.scalars().all())

    has_more = len(all_expenses) > limit
    expenses = all_expenses[:limit]

    next_cursor = None
    if has_more and expenses:
        last = expenses[-1]
        next_cursor = _encode_expense_cursor(last.created_at, last.id)

    return ExpenseListResponse(
        items=[_serialize_expense(e) for e in expenses],
        next_cursor=next_cursor,
    )


@router.get(
    "/expenses/by-musician",
    summary="Reimbursement summary by musician",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
    dependencies=[Depends(require_board)],
)
async def expenses_by_musician(
    fanfare: BandFanfare,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> ExpenseByMusicianListResponse:
    """Board directory of musicians with their pending reimbursement totals."""

    # Start from Musician (LEFT JOIN expenses) so the directory lists the whole
    # current roster, including members with nothing to reimburse (shown "up to
    # date"). Pending invitations are excluded. Somebody who left is excluded
    # too, but only once they are settled: the HAVING keeps them listed while a
    # claim of theirs is pending, that debt being reachable nowhere else — the
    # roster drops them, and their contact details go with the membership.
    # The list shows what the board would reimburse, so it sorts on it.
    due = pending_due()
    waiting = pending_count()
    stmt = (
        with_category(
            select(Musician, waiting, pending_total(), due)
            .select_from(Musician)
            .join(User, col(Musician.user_id) == col(User.id))
            .outerjoin(Expense, col(Expense.musician_id) == col(Musician.id))
        )
        .where(
            Musician.fanfare_id == fanfare.id,
        )
        .options(contains_eager(Musician.user))
        .group_by(col(Musician.id), col(User.id))
        .having(or_(col(Musician.left_at).is_(None), waiting > 0))
        .order_by(due.desc(), col(User.name))
        .offset(offset)
        .limit(limit + 1)
    )

    rows = (await session.execute(stmt)).all()
    has_more = len(rows) > limit
    rows = rows[:limit]

    return ExpenseByMusicianListResponse(
        items=[
            ExpenseByMusicianResponse(
                musician_id=musician.id,
                musician_name=display_name(musician.user),
                musician_avatar=visible_avatar(musician),
                has_left=has_left(musician),
                pending_count=int(pcount or 0),
                pending_total=int(ptotal or 0),
                pending_due=int(pdue or 0),
            )
            for musician, pcount, ptotal, pdue in rows
        ],
        next_offset=offset + limit if has_more else None,
    )


@router.get(
    "/expenses/by-event",
    summary="Reimbursement summary by event",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
    dependencies=[Depends(require_board)],
)
async def expenses_by_event(
    fanfare: BandFanfare,
    session: DbSession,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
    include_no_event: Annotated[
        bool,
        Query(
            description="Add a row for the claims with no event. Older clients "
            "leave it out: they cannot open that row."
        ),
    ] = False,
) -> ExpenseByEventListResponse:
    """Board directory of events with their total reimbursement cost."""
    stmt = by_event_query([fanfare.id], include_no_event).offset(offset)
    rows = (await session.execute(stmt.limit(limit + 1))).all()
    has_more = len(rows) > limit

    return ExpenseByEventListResponse(
        items=[ExpenseByEventResponse(**by_event_fields(row)) for row in rows[:limit]],
        next_offset=offset + limit if has_more else None,
    )


def by_event_query(fanfare_ids: list[UUID], include_no_event: bool) -> Any:
    """Claims summed per event in these bands, the latest event first. The
    claims with no event make one row per band, before the events."""
    claim_count = func.count(col(Expense.id))
    person_count = func.count(func.distinct(col(Expense.musician_id)))

    stmt = with_category(
        select(Event, Expense.fanfare_id, claim_count, pending_count())
        # SQLModel only overloads select() up to four entities, so a fifth
        # column added there types as an error. Appending it keeps mypy.
        .add_columns(person_count, pending_total(), pending_due(), reimbursed_total())
        .select_from(Expense)
        .outerjoin(Event, col(Expense.event_id) == col(Event.id))
        .where(col(Expense.fanfare_id).in_(fanfare_ids))
        .group_by(col(Expense.fanfare_id), col(Event.id))
        .order_by(
            col(Event.start_date).desc().nulls_first(),
            col(Event.id).desc(),
            col(Expense.fanfare_id),
        )
        .options(selectinload(Event.group))
    )
    if not include_no_event:
        stmt = stmt.where(col(Expense.event_id).is_not(None))
    return stmt


def _group_name(event: Event | None) -> str | None:
    """The name of an event's group, when it has one and it is loaded."""
    group = loaded(event, "group") if event else None
    return group.name if group else None


def by_event_fields(row: Any) -> dict[str, Any]:
    """The fields of an `ExpenseByEventResponse`, from a `by_event_query` row."""
    event, _, claims, pending, persons, spent, pdue, paid = row
    return {
        "event_id": event.id if event else None,
        "event_name": event.name if event else None,
        "event_group_name": _group_name(event),
        "event_type": (
            EventType(event.event_type) if event and event.event_type else None
        ),
        "event_start_date": event.start_date if event else None,
        "event_all_day": event.all_day if event else False,
        "claim_count": int(claims or 0),
        "pending_count": int(pending or 0),
        "person_count": int(persons or 0),
        # Cost: what was paid back, plus what the pending claims ask.
        "total_cost": int(paid or 0) + int(spent or 0),
        "pending_due": int(pdue or 0),
        "reimbursed_total": int(paid or 0),
    }


@router.get(
    "/expenses/{expense_id}",
    summary="Get expense detail",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
        404: {"description": "Expense not found"},
    },
)
async def get_expense(
    expense_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
    status_filter: Annotated[str | None, Query(alias="status")] = None,
    event_id: Annotated[
        EventFilter,
        Query(description='An event, or "none" for the claims with no event.'),
    ] = None,
    musician_id: Annotated[UUID | None, Query()] = None,
) -> ExpenseDetailResponse:
    """Get a single expense detail with its neighbors in the filtered list."""
    result = await session.execute(_expense_query().where(Expense.id == expense_id))
    expense = result.scalar_one_or_none()

    if not expense or expense.fanfare_id != fanfare.id:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Expense not found",
        )

    # Non-board members can only see their own expenses
    if not musician.is_board and expense.musician_id != musician.id:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Access denied",
        )

    # Neighbors within the same filtered list (created_at desc, id desc):
    # previous = the more recent claim above, next = the older claim below.
    conditions = _scoped_expense_conditions(
        fanfare.id,
        musician,
        event_id,
        musician_id,
        _parse_expense_statuses(status_filter),
    )
    expense_tuple = tuple_(col(Expense.created_at), col(Expense.id))
    ref_tuple = (expense.created_at, expense.id)

    prev_result = await session.execute(
        select(Expense.id)
        .where(*conditions, expense_tuple > ref_tuple)
        .order_by(col(Expense.created_at).asc(), col(Expense.id).asc())
        .limit(1)
    )
    previous_id = prev_result.scalar_one_or_none()

    next_result = await session.execute(
        select(Expense.id)
        .where(*conditions, expense_tuple < ref_tuple)
        .order_by(col(Expense.created_at).desc(), col(Expense.id).desc())
        .limit(1)
    )
    next_id = next_result.scalar_one_or_none()

    # Unpacked rather than written out again: the seventeen inherited fields come
    # from an ExpenseResponse this function just built, so they cannot be missing
    # or misspelled. What mypy gives up here is a field added to the detail model
    # and left unfed, which Pydantic refuses on the first call instead.
    return ExpenseDetailResponse(
        **_serialize_expense(expense).model_dump(),
        previous_id=previous_id,
        next_id=next_id,
    )


@router.post(
    "/expenses",
    summary="Submit an expense claim",
    status_code=status.HTTP_201_CREATED,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
        400: {"description": "Invalid data"},
    },
)
async def create_expense(
    body: Annotated[ExpenseForm, Form(media_type="multipart/form-data")],
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> ExpenseResponse:
    """Submit a new expense claim with optional attachments."""
    await _check_event(session, fanfare.id, body.event_id)

    if len(body.files) > MAX_ATTACHMENTS_PER_EXPENSE:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_ATTACHMENTS,
            detail=f"Maximum {MAX_ATTACHMENTS_PER_EXPENSE} attachments per expense",
            params={"max": MAX_ATTACHMENTS_PER_EXPENSE},
        )

    # Validate files before saving anything
    file_contents = await read_valid_files(body.files, ALLOWED_ATTACHMENT_TYPES)
    await ensure_room(session, fanfare, received(file_contents))
    category = await _resolve_category(session, fanfare.id, body.category_id)

    # Board members can submit on behalf of another musician
    target_musician_id = musician.id
    if body.musician_id is not None:
        if not musician.is_board:
            raise ApiError(
                status_code=status.HTTP_403_FORBIDDEN,
                code=ErrorCode.FORBIDDEN,
                detail="Only board members can submit on behalf of others",
            )
        await _check_claimant(session, fanfare.id, body.musician_id)
        target_musician_id = body.musician_id

    expense = Expense(
        fanfare_id=fanfare.id,
        event_id=body.event_id,
        spent_on=body.spent_on,
        musician_id=target_musician_id,
        amount=body.amount,
        comment=body.comment,
    )
    # Set through the relationship, so the activity below can read its name
    # without a lazy load.
    expense.category = category
    session.add(expense)
    await session.flush()

    await _save_attachments(session, expense.id, file_contents)

    record_expense_submitted(
        session,
        expense=expense,
        fanfare_id=fanfare.id,
        actor_id=user.id,
    )
    held = await hold(session, HeldTopic.EXPENSE_SUBMITTED, expense.id, user.id)
    await session.commit()
    await schedule_held(HeldTopic.EXPENSE_SUBMITTED, expense.id, held)

    # Reload with relationships
    result = await session.execute(_expense_query().where(Expense.id == expense.id))
    expense = result.scalar_one()

    return _serialize_expense(expense)


@router.patch(
    "/expenses/{expense_id}",
    summary="Edit an expense claim",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not allowed"},
        404: {"description": "Expense not found"},
    },
)
async def edit_expense(
    expense_id: UUID,
    body: Annotated[ExpenseEditForm, Form(media_type="multipart/form-data")],
    empty: EmptyFormFields,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> ExpenseResponse:
    """Edit an expense claim. Its musician edits it while pending. The board
    edits any, and may give it to another musician."""
    body = body.with_empty_values(empty)
    result = await session.execute(_expense_query().where(Expense.id == expense_id))
    expense = result.scalar_one_or_none()

    if not expense or expense.fanfare_id != fanfare.id:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Expense not found",
        )

    if expense.musician_id != musician.id and not musician.is_board:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Not allowed",
        )

    if not musician.is_board and expense.status != ExpenseStatus.PENDING:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.EXPENSE_NOT_PENDING,
            detail="Only pending expenses can be edited",
        )

    await _check_event(session, fanfare.id, body.event_id)

    # The new musician and their user, when the claim changes hands.
    claimant: tuple[UUID, UUID] | None = None
    if body.musician_id is not None and body.musician_id != expense.musician_id:
        if not musician.is_board:
            raise ApiError(
                status_code=status.HTTP_403_FORBIDDEN,
                code=ErrorCode.FORBIDDEN,
                detail="Only board members can choose whom a claim is for",
            )
        user_id = await _check_claimant(session, fanfare.id, body.musician_id)
        claimant = (body.musician_id, user_id)

    # Attachments: enforce the per-expense limit, then apply removals and additions.
    remove_ids = set(body.remove_attachment_ids)
    kept = [a for a in expense.attachments if a.id not in remove_ids]
    if len(kept) + len(body.files) > MAX_ATTACHMENTS_PER_EXPENSE:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.TOO_MANY_ATTACHMENTS,
            detail=f"Maximum {MAX_ATTACHMENTS_PER_EXPENSE} attachments per expense",
            params={"max": MAX_ATTACHMENTS_PER_EXPENSE},
        )
    file_contents = await read_valid_files(body.files, ALLOWED_ATTACHMENT_TYPES)
    await ensure_room(
        session,
        fanfare,
        received(file_contents),
        freed=sum(a.size for a in expense.attachments if a.id in remove_ids),
    )
    # Left out by a client from before categories: the claim keeps its own.
    if body.category_id is not None:
        expense.category = await _resolve_category(
            session, fanfare.id, body.category_id
        )

    dropped_files = []
    for att in expense.attachments:
        if att.id in remove_ids:
            dropped_files.append(att.filename)
            await session.delete(att)

    await _save_attachments(session, expense.id, file_contents)

    if claimant is not None:
        expense.musician_id, user_id = claimant
        await give_expense_activity(session, expense_id=expense.id, user_id=user_id)
    expense.amount = body.amount
    expense.event_id = body.event_id
    expense.spent_on = body.spent_on
    expense.comment = body.comment
    expense.updated_at = datetime.now(UTC)
    session.add(expense)
    await session.commit()
    for filename in dropped_files:
        await private_files.delete(filename)

    # Reload with relationships; populate_existing refreshes the cached
    # attachments collection after add/remove.
    result = await session.execute(
        _expense_query()
        .where(Expense.id == expense.id)
        .execution_options(populate_existing=True)
    )
    expense = result.scalar_one()

    return _serialize_expense(expense)


@router.delete(
    "/expenses/{expense_id}",
    summary="Delete an expense claim",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not allowed"},
        404: {"description": "Expense not found"},
    },
)
async def delete_expense(
    expense_id: UUID,
    fanfare: BandFanfare,
    musician: BandMusician,
    session: DbSession,
) -> None:
    """Delete an expense claim. Submitter can delete pending; board can delete any."""
    result = await session.execute(
        select(Expense)
        .where(Expense.id == expense_id)
        .options(selectinload(Expense.attachments))
    )
    expense = result.scalar_one_or_none()

    if not expense or expense.fanfare_id != fanfare.id:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Expense not found",
        )

    if musician.is_board:
        pass  # Board can delete any expense
    elif expense.musician_id == musician.id:
        if expense.status != ExpenseStatus.PENDING:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.EXPENSE_NOT_PENDING,
                detail="Only pending expenses can be cancelled",
            )
    else:
        raise ApiError(
            status_code=status.HTTP_403_FORBIDDEN,
            code=ErrorCode.FORBIDDEN,
            detail="Not allowed",
        )

    files = [att.filename for att in expense.attachments]
    await session.delete(expense)
    await session.commit()
    for filename in files:
        await private_files.delete(filename)


@router.post(
    "/expenses/reimburse",
    summary="Batch reimburse expenses",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        400: {"description": "Invalid data"},
    },
    dependencies=[Depends(require_board)],
)
async def batch_reimburse(
    body: BatchReimburseRequest,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> ExpenseBatchResponse:
    """Settle claims, each at its amount and with an optional note (board only)."""
    decisions = {item.id: (item.reimbursed_amount, item.note) for item in body.items}
    return await _settle(session, fanfare, user, decisions)


async def _settle(
    session: DbSession,
    fanfare: Fanfare,
    user: User,
    decisions: dict[UUID, tuple[int, str | None]],
) -> ExpenseBatchResponse:
    """Settle the pending claims of a band: each at its amount, from nothing to
    what was spent, with the board's note to the musician if any."""
    result = await session.execute(
        _expense_query().where(col(Expense.id).in_(list(decisions)))
    )
    expenses = list(result.scalars().all())

    if len(expenses) != len(decisions):
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="Some expenses not found",
        )

    # Verify all belong to this fanfare and are pending
    for expense in expenses:
        if expense.fanfare_id != fanfare.id:
            raise ApiError(
                status_code=status.HTTP_404_NOT_FOUND,
                code=ErrorCode.NOT_FOUND,
                detail="Some expenses not found",
            )
        if expense.status != ExpenseStatus.PENDING:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.EXPENSE_NOT_PENDING,
                detail=f"Expense {expense.id} is not pending",
            )
        # The band pays back at most what was spent. The app keeps the amount
        # within it, but an older client or a direct call does not.
        if decisions[expense.id][0] > expense.amount:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.REIMBURSED_ABOVE_SPENT,
                detail=f"Expense {expense.id} cannot be reimbursed above its amount",
            )

    now = datetime.now(UTC)
    for expense in expenses:
        amount, note = decisions[expense.id]
        expense.status = ExpenseStatus.REIMBURSED
        expense.decided_at = now
        expense.reimbursed_amount = amount
        expense.board_note = (note or "").strip() or None
        expense.updated_at = now
        session.add(expense)
        record_expense_decision(
            session,
            expense=expense,
            fanfare_id=fanfare.id,
            actor_id=user.id,
            owner_user_id=expense.musician.user_id,
        )

    await session.commit()

    # Notify each musician once
    musicians_to_notify: dict[UUID, list[Expense]] = {}
    for expense in expenses:
        musicians_to_notify.setdefault(expense.musician_id, []).append(expense)

    for musician_id, musician_expenses in musicians_to_notify.items():
        await send_expenses_settled(musician_id, *settlement(musician_expenses))

    return ExpenseBatchResponse(items=[_serialize_expense(e) for e in expenses])
