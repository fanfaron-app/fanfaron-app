"""Recording and querying of activity-feed entries."""

import re
from collections.abc import Collection, Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any, cast
from uuid import UUID

import mistune
from sqlalchemy import ColumnElement, and_, delete, exists, func, or_, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only, selectinload
from sqlmodel import col, select

from fanfaron.database import affected_rows
from fanfaron.models.activity import Activity
from fanfaron.models.attendance import Attendance
from fanfaron.models.base import (
    ActivityTargetType,
    ActivityType,
    ActivityVisibility,
    ConfirmationStatus,
    ExpenseStatus,
)
from fanfaron.models.event import Event
from fanfaron.models.expense import Expense
from fanfaron.models.fanfare import Fanfare
from fanfaron.models.labels import loaded
from fanfaron.models.musician import Musician
from fanfaron.schemas import DocModel
from fanfaron.services.event_dates import not_over_clause
from fanfaron.services.expense_categories import expense_label
from fanfaron.services.storage import logo_url
from fanfaron.services.visibility import display_name, visible_name

if TYPE_CHECKING:
    from fanfaron.models.announcement import Announcement
    from fanfaron.models.piece import Piece


def _add(
    session: AsyncSession,
    *,
    fanfare_id: UUID,
    activity_type: ActivityType,
    actor_id: UUID | None,
    payload: dict[str, Any],
    event_id: UUID | None = None,
    piece_id: UUID | None = None,
    announcement_id: UUID | None = None,
    expense_id: UUID | None = None,
    musician_id: UUID | None = None,
    visibility: ActivityVisibility = ActivityVisibility.ALL,
    visible_to_user_id: UUID | None = None,
) -> Activity:
    """Stage a new activity within the caller's transaction (no commit)."""
    activity = Activity(
        fanfare_id=fanfare_id,
        type=activity_type,
        actor_id=actor_id,
        event_id=event_id,
        piece_id=piece_id,
        announcement_id=announcement_id,
        expense_id=expense_id,
        musician_id=musician_id,
        payload=payload,
        visibility=visibility,
        visible_to_user_id=visible_to_user_id,
    )
    session.add(activity)
    return activity


def record_fanfare_created(
    session: AsyncSession, *, fanfare_id: UUID, actor_id: UUID
) -> Activity:
    """Record that a band was founded."""
    return _add(
        session,
        fanfare_id=fanfare_id,
        activity_type=ActivityType.FANFARE_CREATED,
        actor_id=actor_id,
        payload={},
    )


def record_event_created(
    session: AsyncSession, *, event: Event, actor_id: UUID
) -> Activity:
    """Record that an event was created."""
    return _add(
        session,
        fanfare_id=event.fanfare_id,
        activity_type=ActivityType.EVENT_CREATED,
        actor_id=actor_id,
        event_id=event.id,
        payload={},
    )


_EVENT_STATUS_TYPES: dict[str, ActivityType] = {
    ConfirmationStatus.CONFIRMED: ActivityType.EVENT_CONFIRMED,
    ConfirmationStatus.CANCELLED: ActivityType.EVENT_CANCELLED,
}


def record_event_status_change(
    session: AsyncSession, *, event: Event, actor_id: UUID
) -> Activity | None:
    """Record an event confirmation or cancellation; skip other transitions."""
    activity_type = _EVENT_STATUS_TYPES.get(event.confirmation_status)
    if activity_type is None:
        return None

    return _add(
        session,
        fanfare_id=event.fanfare_id,
        activity_type=activity_type,
        actor_id=actor_id,
        event_id=event.id,
        payload={},
    )


HELD_LOOKBACK = timedelta(days=2)
"""How far back the periodic task looks for events that are over. Long enough
for an event confirmed the day after, or for a worker that was down. Short
enough that the first run does not fill the feed with old events."""


async def record_held_events(session: AsyncSession, now: datetime) -> int:
    """Record the confirmed events that ended lately, once each.

    Returns the number of events recorded. The caller commits.
    """
    already = exists().where(
        col(Activity.event_id) == col(Event.id),
        col(Activity.type) == ActivityType.EVENT_HELD,
    )
    result = await session.execute(
        select(Event)
        .join(Fanfare, col(Fanfare.id) == col(Event.fanfare_id))
        .where(
            # A band without events, or on its way out, gets no new entries.
            Fanfare.events_enabled,
            col(Fanfare.deletion_requested_at).is_(None),
            col(Event.confirmation_status) == ConfirmationStatus.CONFIRMED,
            not_over_clause(now - HELD_LOOKBACK),
            ~not_over_clause(now),
            ~already,
        )
    )
    events = list(result.scalars().all())
    for event in events:
        record_event_held(session, event)

    return len(events)


def record_event_held(session: AsyncSession, event: Event) -> Activity:
    """Record that an event took place."""
    return _add(
        session,
        fanfare_id=event.fanfare_id,
        activity_type=ActivityType.EVENT_HELD,
        actor_id=None,
        event_id=event.id,
        payload={},
    )


def record_event_state_change(
    session: AsyncSession,
    *,
    event: Event,
    organizers: Sequence["Musician"],
    activity_type: ActivityType,
) -> None:
    """Record an event playability flip for the board and its organizers.

    Fans out to a BOARD activity plus one USER activity per non-board organizer,
    so both audiences see it without a duplicate for board organizers.
    """
    _add(
        session,
        fanfare_id=event.fanfare_id,
        activity_type=activity_type,
        actor_id=None,
        event_id=event.id,
        payload={},
        visibility=ActivityVisibility.BOARD,
    )
    for organizer in organizers:
        if organizer.is_board:
            continue

        _add(
            session,
            fanfare_id=event.fanfare_id,
            activity_type=activity_type,
            actor_id=None,
            event_id=event.id,
            payload={},
            visibility=ActivityVisibility.USER,
            visible_to_user_id=organizer.user_id,
        )


def record_piece_added(
    session: AsyncSession, *, piece: "Piece", actor_id: UUID
) -> Activity:
    """Record that a score was added to the library."""
    return _add(
        session,
        fanfare_id=piece.fanfare_id,
        activity_type=ActivityType.PIECE_ADDED,
        actor_id=actor_id,
        piece_id=piece.id,
        payload={"subject": piece.title},
    )


_BLOCK_SEPARATORS = {
    "paragraph",
    "heading",
    "list_item",
    "block_quote",
    "block_code",
    "thematic_break",
}
_markdown_ast = mistune.create_markdown(renderer=None)


def _ast_text(tokens: list[dict[str, Any]]) -> str:
    """Concatenate the text of a mistune AST, spacing out block-level nodes."""
    parts: list[str] = []
    for token in tokens:
        children = token.get("children")
        if children:
            parts.append(_ast_text(children))
        else:
            parts.append(token.get("raw", ""))

        if token.get("type") in _BLOCK_SEPARATORS:
            parts.append(" ")

    return "".join(parts)


def plain_excerpt(content: str, limit: int = 200) -> str:
    """Strip Markdown to plain text (via mistune's AST) for a preview."""
    tokens = cast("list[dict[str, Any]]", _markdown_ast(content))
    return re.sub(r"\s+", " ", _ast_text(tokens)).strip()[:limit]


def record_announcement_published(
    session: AsyncSession,
    *,
    announcement: "Announcement",
    actor_id: UUID,
) -> Activity:
    """Record that an announcement was published."""
    return _add(
        session,
        fanfare_id=announcement.fanfare_id,
        activity_type=ActivityType.ANNOUNCEMENT_PUBLISHED,
        actor_id=actor_id,
        announcement_id=announcement.id,
        payload={
            "subject": announcement.title or "",
            "excerpt": plain_excerpt(announcement.content),
        },
    )


def record_expense_submitted(
    session: AsyncSession,
    *,
    expense: "Expense",
    fanfare_id: UUID,
    actor_id: UUID,
) -> Activity:
    """Record a new reimbursement claim (visible to the board)."""
    return _add(
        session,
        fanfare_id=fanfare_id,
        activity_type=ActivityType.EXPENSE_SUBMITTED,
        actor_id=actor_id,
        expense_id=expense.id,
        payload={"subject": expense_label(expense), "amount": expense.amount},
        visibility=ActivityVisibility.BOARD,
    )


_EXPENSE_DECISION_TYPES: dict[str, ActivityType] = {
    ExpenseStatus.REIMBURSED: ActivityType.EXPENSE_REIMBURSED,
}


def record_expense_decision(
    session: AsyncSession,
    *,
    expense: "Expense",
    fanfare_id: UUID,
    actor_id: UUID,
    owner_user_id: UUID,
) -> Activity | None:
    """Record that the board settled a claim (visible to its owner only)."""
    activity_type = _EXPENSE_DECISION_TYPES.get(expense.status)
    if activity_type is None:
        return None

    # A settled claim always has its amount, nothing included.
    payload: dict[str, Any] = {
        "subject": expense_label(expense),
        "amount": expense.reimbursed_amount or 0,
    }
    if expense.board_note:
        payload["note"] = plain_excerpt(expense.board_note)

    return _add(
        session,
        fanfare_id=fanfare_id,
        activity_type=activity_type,
        actor_id=actor_id,
        expense_id=expense.id,
        payload=payload,
        visibility=ActivityVisibility.USER,
        visible_to_user_id=owner_user_id,
    )


async def give_expense_activity(
    session: AsyncSession, *, expense_id: UUID, user_id: UUID
) -> None:
    """Show a claim's settlement to the user of the musician it now belongs to,
    and no longer to the one it was taken from."""
    await session.execute(
        update(Activity)
        .where(
            col(Activity.expense_id) == expense_id,
            col(Activity.visibility) == ActivityVisibility.USER,
        )
        .values(visible_to_user_id=user_id)
    )


def record_member_joined(
    session: AsyncSession,
    *,
    fanfare_id: UUID,
    musician_id: UUID,
    actor_id: UUID,
) -> Activity:
    """Record that a musician joined the band."""
    return _add(
        session,
        fanfare_id=fanfare_id,
        activity_type=ActivityType.MEMBER_JOINED,
        actor_id=actor_id,
        musician_id=musician_id,
        payload={},
    )


def record_member_left(
    session: AsyncSession,
    *,
    fanfare_id: UUID,
    musician_id: UUID,
    actor_id: UUID,
) -> Activity:
    """Record that a musician left the band."""
    return _add(
        session,
        fanfare_id=fanfare_id,
        activity_type=ActivityType.MEMBER_LEFT,
        actor_id=actor_id,
        musician_id=musician_id,
        payload={},
    )


def record_board_change(
    session: AsyncSession,
    *,
    fanfare_id: UUID,
    musician_id: UUID,
    actor_id: UUID,
    granted: bool,
) -> Activity:
    """Record a musician joining or leaving the board."""
    activity_type = (
        ActivityType.BOARD_GRANTED if granted else ActivityType.BOARD_REVOKED
    )
    return _add(
        session,
        fanfare_id=fanfare_id,
        activity_type=activity_type,
        actor_id=actor_id,
        musician_id=musician_id,
        payload={},
    )


def record_board_declined(
    session: AsyncSession,
    *,
    fanfare_id: UUID,
    musician_id: UUID,
    actor_id: UUID,
) -> Activity:
    """Record a member turning down an invitation onto the board. Seen by the
    board only: nobody else knew of the invitation."""
    return _add(
        session,
        fanfare_id=fanfare_id,
        activity_type=ActivityType.BOARD_DECLINED,
        actor_id=actor_id,
        musician_id=musician_id,
        payload={},
        visibility=ActivityVisibility.BOARD,
    )


def _visibility_clause(
    *,
    all_fanfare_ids: Sequence[UUID],
    board_fanfare_ids: Sequence[UUID],
    user_id: UUID,
) -> Any:
    """Build the audience filter for a reader across their bands."""
    return or_(
        and_(
            col(Activity.visibility) == ActivityVisibility.ALL,
            col(Activity.fanfare_id).in_(all_fanfare_ids),
        ),
        and_(
            col(Activity.visibility) == ActivityVisibility.BOARD,
            col(Activity.fanfare_id).in_(board_fanfare_ids),
        ),
        and_(
            col(Activity.visibility) == ActivityVisibility.USER,
            col(Activity.visible_to_user_id) == user_id,
            col(Activity.fanfare_id).in_(all_fanfare_ids),
        ),
    )


def _event_shows() -> ColumnElement[bool]:
    """Leave out the entries about a deleted event."""
    return or_(
        col(Activity.event_id).is_(None),
        exists().where(col(Event.id) == col(Activity.event_id)),
    )


async def list_activity(
    session: AsyncSession,
    *,
    all_fanfare_ids: Sequence[UUID],
    board_fanfare_ids: Sequence[UUID],
    user_id: UUID,
    cursor: UUID | None = None,
    limit: int = 20,
) -> tuple[list[Activity], UUID | None]:
    """Return a page of visible activities (newest first) and the next cursor."""
    if not all_fanfare_ids:
        return [], None

    stmt = select(Activity).where(
        _visibility_clause(
            all_fanfare_ids=all_fanfare_ids,
            board_fanfare_ids=board_fanfare_ids,
            user_id=user_id,
        ),
        _event_shows(),
    )
    if cursor is not None:
        stmt = stmt.where(col(Activity.id) < cursor)

    stmt = (
        stmt.order_by(col(Activity.id).desc())
        .limit(limit + 1)
        .options(
            selectinload(Activity.fanfare),
            selectinload(Activity.actor),
            selectinload(Activity.event).options(
                load_only(
                    Event.name,
                    Event.event_type,
                    Event.start_date,
                    Event.all_day,
                    Event.group_id,
                ),
                selectinload(Event.group),
            ),
            selectinload(Activity.musician).selectinload(Musician.user),
        )
    )
    rows = list((await session.execute(stmt)).scalars().all())
    has_more = len(rows) > limit
    items = rows[:limit]
    next_cursor = items[-1].id if has_more and items else None
    return items, next_cursor


async def count_unseen(
    session: AsyncSession,
    *,
    fanfare_id: UUID,
    user_id: UUID,
    is_board: bool,
    since: datetime | None,
) -> int:
    """Count activities in one band visible to the reader and newer than `since`."""
    conditions = [
        col(Activity.visibility) == ActivityVisibility.ALL,
        and_(
            col(Activity.visibility) == ActivityVisibility.USER,
            col(Activity.visible_to_user_id) == user_id,
        ),
    ]
    if is_board:
        conditions.append(col(Activity.visibility) == ActivityVisibility.BOARD)

    stmt = (
        select(func.count())
        .select_from(Activity)
        .where(col(Activity.fanfare_id) == fanfare_id, or_(*conditions), _event_shows())
    )
    if since is not None:
        stmt = stmt.where(col(Activity.created_at) > since)

    return (await session.execute(stmt)).scalar_one()


async def mark_seen(session: AsyncSession, musician_ids: Collection[UUID]) -> None:
    """Advance the activity high-water mark of these musicians to now.

    A plain UPDATE, not a change to loaded rows: a feed is a read, and a
    membership deleted while it ran (a band purged, a demo left) is skipped
    rather than failing the read.
    """
    await session.execute(
        update(Musician)
        .where(col(Musician.id).in_(musician_ids))
        .values(last_activity_seen_at=datetime.now(UTC))
    )


def _to_utc(value: datetime) -> datetime:
    """Treat a naive datetime (as stored by SQLite) as UTC for safe comparison."""
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


def is_unseen(created_at: datetime, seen: datetime | None) -> bool:
    """Whether an activity is newer than the reader's high-water mark."""
    return seen is None or _to_utc(created_at) > _to_utc(seen)


async def purge_old_activities(session: AsyncSession, older_than: datetime) -> int:
    """Delete activities created before `older_than`; return the number removed."""
    result = await session.execute(
        delete(Activity).where(col(Activity.created_at) < older_than)
    )
    return affected_rows(result)


async def _event_statuses(
    session: AsyncSession,
    *,
    event_ids: Sequence[UUID],
    musician_ids: Sequence[UUID],
) -> dict[UUID, str]:
    """Map event id → the reader's attendance status (for inline feed actions)."""
    if not event_ids or not musician_ids:
        return {}

    result = await session.execute(
        select(Attendance.event_id, Attendance.status).where(
            col(Attendance.event_id).in_(event_ids),
            col(Attendance.musician_id).in_(musician_ids),
        )
    )
    return {row[0]: row[1].value for row in result.all()}


async def _claim_counts(
    session: AsyncSession,
    items: Sequence[Activity],
    *,
    board_fanfare_ids: Collection[UUID],
    musician_ids: Sequence[UUID],
) -> dict[UUID, int]:
    """Map the event of each "took place" entry → the claims on it the reader
    can see: every claim for the band's board, their own for anybody else."""
    held = [a for a in items if a.type == ActivityType.EVENT_HELD and a.event_id]
    every = [a.event_id for a in held if a.fanfare_id in board_fanfare_ids]
    own = [a.event_id for a in held if a.fanfare_id not in board_fanfare_ids]
    counts: dict[UUID, int] = {}
    for event_ids, extra in (
        (every, ()),
        (own, (col(Expense.musician_id).in_(musician_ids),)),
    ):
        if not event_ids:
            continue

        result = await session.execute(
            select(Expense.event_id, func.count())
            .where(col(Expense.event_id).in_(event_ids), *extra)
            .group_by(col(Expense.event_id))
        )
        # The filter above leaves out claims with no event.
        counts.update({cast(UUID, row[0]): row[1] for row in result.all()})

    return counts


_TARGET_TYPES: tuple[tuple[str, ActivityTargetType], ...] = (
    ("event_id", ActivityTargetType.EVENT),
    ("piece_id", ActivityTargetType.PIECE),
    ("announcement_id", ActivityTargetType.ANNOUNCEMENT),
    ("expense_id", ActivityTargetType.EXPENSE),
    ("musician_id", ActivityTargetType.MUSICIAN),
)


def _target_of(activity: Activity) -> tuple[ActivityTargetType | None, UUID | None]:
    """The kind and id of what an entry is about, for the client to route on."""
    for column, target_type in _TARGET_TYPES:
        target_id = getattr(activity, column)
        if target_id is not None:
            return target_type, target_id

    return None, None


class ActivityResponse(DocModel):
    """One entry of an activity feed, as `_serialize_activity` sends it."""

    id: UUID
    type: ActivityType
    created_at: datetime
    target_type: ActivityTargetType | None
    """What the entry is about, for the client to route on. Null for an entry
    that points at nothing openable."""

    target_id: UUID | None
    payload: dict[str, Any]
    """Whatever this entry's own type carries. Genuinely heterogeneous: the
    shape follows `type`, and the names in it are resolved at read time rather
    than read back from the copy written at the time."""

    fanfare_name: str
    fanfare_slug: str
    """Carried on every row because the aggregated feed mixes bands, where the
    route no longer says which one a row belongs to."""

    fanfare_logo: str | None
    my_status: str | None
    """The reader's own attendance, for the inline buttons. Null when the entry
    is not about an event, or the reader never answered."""

    is_new: bool
    claim_count: int | None = None
    """On a "took place" entry, the claims on the event the reader can see:
    every one for the band's board, their own for anybody else. Null on the
    other entries."""


def _serialize_activity(
    activity: Activity,
    *,
    is_new: bool,
    my_status: str | None,
    claim_count: int | None = None,
) -> ActivityResponse:
    """Serialize an activity for the feed API (band info included for the multi feed)."""
    fanfare = activity.fanfare
    payload = dict(activity.payload)
    target_type, target_id = _target_of(activity)

    # Names are resolved here rather than read back from the payload they used
    # to be copied into: a copy frozen at write time keeps naming somebody long
    # after they closed their account and the app told them their data was
    # gone. No actor id means a state change nobody triggered, or an account
    # deleted outright — both are entries to leave unattributed rather than
    # credit to a placeholder.
    if activity.actor_id is not None:
        payload["actor_name"] = display_name(activity.actor)

    if activity.musician_id is not None:
        payload["member_name"] = visible_name(activity.musician)

    # The event is read for the same reason: its label follows a rename and
    # the reader's language, and an event with no name needs its date to be
    # told apart from the other rehearsals.
    if activity.event is not None:
        # Entries written before then still hold a copy of the label.
        payload.pop("subject", None)
        payload["event_name"] = activity.event.name
        group = loaded(activity.event, "group")
        payload["event_group_name"] = group.name if group else None
        payload["event_type"] = activity.event.event_type
        payload["event_start"] = activity.event.start_date.isoformat()
        payload["event_all_day"] = activity.event.all_day

    return ActivityResponse(
        id=activity.id,
        type=activity.type,
        created_at=activity.created_at,
        target_type=target_type,
        target_id=target_id,
        payload=payload,
        fanfare_name=fanfare.name,
        fanfare_slug=fanfare.slug,
        fanfare_logo=logo_url(fanfare.logo),
        my_status=my_status,
        is_new=is_new,
        claim_count=claim_count,
    )


async def serialize_feed(
    session: AsyncSession,
    items: Sequence[Activity],
    *,
    reader_musician_ids: Sequence[UUID],
    board_fanfare_ids: Collection[UUID],
    seen_by_fanfare: Mapping[UUID, datetime | None],
) -> list[ActivityResponse]:
    """Serialize a page of the feed, resolving everything it shows of others.

    Both feeds go through this so neither has to remember what a row needs on
    top of its own columns: the reader's attendance, for the inline buttons,
    and the claims on an event that took place, for its expense button.
    """
    statuses = await _event_statuses(
        session,
        event_ids=[a.event_id for a in items if a.event_id],
        musician_ids=reader_musician_ids,
    )
    claims = await _claim_counts(
        session,
        items,
        board_fanfare_ids=board_fanfare_ids,
        musician_ids=reader_musician_ids,
    )
    return [
        _serialize_activity(
            a,
            is_new=is_unseen(a.created_at, seen_by_fanfare.get(a.fanfare_id)),
            my_status=statuses.get(a.event_id) if a.event_id else None,
            claim_count=(
                claims.get(a.event_id, 0)
                if a.type == ActivityType.EVENT_HELD and a.event_id
                else None
            ),
        )
        for a in items
        # The band is loaded by a second query. A band deleted in between
        # leaves its entries without one, and they go with it.
        if a.fanfare is not None
    ]
