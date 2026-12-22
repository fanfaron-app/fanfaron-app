"""Event playability computation from pupitres and attendances."""

from dataclasses import dataclass, field
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.models import Attendance, AttendanceStatus, Event, Instrument, Pupitre
from fanfaron.schemas import DocModel
from fanfaron.services.event_dates import upcoming_clause


class PupitrePlayabilityResponse(DocModel):
    """Whether one desk has the people it needs."""

    instrument_kind: str
    present_count: int
    maybe_count: int
    """Answered "maybe": enough to make a desk uncertain, not enough to fill
    it."""

    minimum_required: int
    status: str
    """`playable`, `uncertain` or `not_playable`, for this desk alone."""


class PlayabilityResponse(DocModel):
    """Whether the band can play an event, desk by desk and overall."""

    status: str
    """The worst desk decides: one short desk makes the whole event
    `not_playable`."""

    pupitres: list[PupitrePlayabilityResponse]


def compute_playability(
    pupitres: list[Pupitre], attendances: list[Attendance]
) -> PlayabilityResponse | None:
    """Compute playability status per pupitre and aggregate."""
    if not pupitres:
        return None

    # Effective instrument per attendance: alternate if set, else primary
    def effective_instrument_id(att: Attendance) -> UUID | None:
        if att.alternate_instrument_id:
            return att.alternate_instrument_id

        if att.musician and att.musician.primary_instrument_id:
            return att.musician.primary_instrument_id

        return None

    pupitre_results: list[PupitrePlayabilityResponse] = []
    statuses = []

    for pupitre in pupitres:
        present_count = 0
        maybe_count = 0
        for att in attendances:
            eid = effective_instrument_id(att)
            if eid != pupitre.instrument_id:
                continue

            if att.status == AttendanceStatus.PRESENT:
                present_count += 1
            elif att.status == AttendanceStatus.MAYBE:
                maybe_count += 1

        if present_count >= pupitre.minimum_required:
            p_status = "playable"
        elif present_count + maybe_count >= pupitre.minimum_required:
            p_status = "uncertain"
        else:
            p_status = "not_playable"

        statuses.append(p_status)
        pupitre_results.append(
            PupitrePlayabilityResponse(
                instrument_kind=pupitre.instrument.kind,
                present_count=present_count,
                maybe_count=maybe_count,
                minimum_required=pupitre.minimum_required,
                status=p_status,
            )
        )

    if any(s == "not_playable" for s in statuses):
        aggregate = "not_playable"
    elif any(s == "uncertain" for s in statuses):
        aggregate = "uncertain"
    else:
        aggregate = "playable"

    return PlayabilityResponse(status=aggregate, pupitres=pupitre_results)


def is_complete(status: str | None) -> bool:
    """Whether every desk is filled by people who said they are coming.

    "Maybe" answers do not fill a desk. A band without required desks is
    always complete.
    """
    return status in (None, "playable")


def _status(result: PlayabilityResponse | None) -> str | None:
    """The aggregate status of a playability result, if any."""
    return result.status if result else None


async def load_pupitres(session: AsyncSession, fanfare_id: UUID) -> list[Pupitre]:
    """Return a band's desks with their instrument, in the order of the line-up."""
    result = await session.execute(
        select(Pupitre)
        .join(Instrument, col(Pupitre.instrument_id) == col(Instrument.id))
        .where(col(Pupitre.fanfare_id) == fanfare_id)
        .options(selectinload(Pupitre.instrument))
        .order_by(col(Instrument.position))
    )
    return list(result.scalars().all())


async def load_playability_status(session: AsyncSession, event: Event) -> str | None:
    """Aggregate playability status for an event ("playable"/"uncertain"/"not_playable")."""
    pupitres = await load_pupitres(session, event.fanfare_id)
    att_result = await session.execute(
        select(Attendance)
        .where(col(Attendance.event_id) == event.id)
        .options(selectinload(Attendance.musician))
    )
    attendances = list(att_result.scalars().all())
    return _status(compute_playability(pupitres, attendances))


@dataclass
class LineUp:
    """A band's upcoming events with the answers given for them."""

    fanfare_id: UUID
    events: list[Event]
    attendances: dict[UUID, list[Attendance]]
    before: dict[UUID, bool] = field(default_factory=dict)
    """Whether each event was complete when the line-up was loaded."""

    async def states(self, session: AsyncSession) -> dict[UUID, bool]:
        """Return whether each event is complete with the band's desks as they
        are now, and the answers as they were loaded."""
        pupitres = await load_pupitres(session, self.fanfare_id)
        return {
            event.id: is_complete(
                _status(compute_playability(pupitres, self.attendances[event.id]))
            )
            for event in self.events
        }


async def load_line_up(session: AsyncSession, fanfare_id: UUID) -> LineUp:
    """Load a band's upcoming events, their answers and whether each is
    complete.

    The events stay locked until the transaction ends. The check that announces
    a flip waits for it, so it never mistakes a board change for an answer.
    """
    # key_share: FOR NO KEY UPDATE, so answers and comments can still be added
    # to these events meanwhile. populate_existing: a row the session already
    # holds is read again, so the lock and the state it protects come from the
    # same read.
    result = await session.execute(
        select(Event)
        .where(
            col(Event.fanfare_id) == fanfare_id,
            upcoming_clause(datetime.now(UTC)),
        )
        .order_by(col(Event.id))
        .with_for_update(key_share=True)
        .execution_options(populate_existing=True)
    )
    events = list(result.scalars().all())
    attendances: dict[UUID, list[Attendance]] = {event.id: [] for event in events}
    if events:
        att_result = await session.execute(
            select(Attendance)
            .where(col(Attendance.event_id).in_(list(attendances)))
            .options(selectinload(Attendance.musician))
            .execution_options(populate_existing=True)
        )
        for attendance in att_result.scalars().all():
            attendances[attendance.event_id].append(attendance)

    line_up = LineUp(fanfare_id, events, attendances)
    line_up.before = await line_up.states(session)
    return line_up


async def resync_baselines(session: AsyncSession, fanfare_id: UUID) -> None:
    """Set the announced playability of a band's upcoming events to their
    current state."""
    line_up = await load_line_up(session, fanfare_id)
    for event in line_up.events:
        event.notified_complete = line_up.before[event.id]

    await session.commit()


async def absorb_line_up_change(session: AsyncSession, line_up: LineUp) -> None:
    """Move the announced state of the events a board change flipped, so the
    feed says nothing about it. The caller commits.

    Only the change to the desks counts: the answers are those loaded before
    it, so an answer given meanwhile is still announced by its own check. An
    event whose announced state already differed before the change has a flip
    from an answer still to announce. It is left to its pending check.
    """
    await session.flush()
    after = await line_up.states(session)
    for event in line_up.events:
        was = line_up.before[event.id]
        if was == event.notified_complete and after[event.id] != was:
            event.notified_complete = after[event.id]


async def events_on_main_instrument(
    session: AsyncSession, musician_id: UUID
) -> list[UUID]:
    """Return the upcoming events where a musician's answer counts for their
    main instrument."""
    result = await session.execute(
        select(Attendance.event_id).where(
            col(Attendance.musician_id) == musician_id,
            col(Attendance.alternate_instrument_id).is_(None),
            col(Attendance.event_id).in_(
                select(Event.id).where(upcoming_clause(datetime.now(UTC)))
            ),
        )
    )
    return list(result.scalars().all())
