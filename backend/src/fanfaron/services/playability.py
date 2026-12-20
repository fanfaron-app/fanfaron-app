"""Event playability computation from pupitres and attendances."""

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.models import Attendance, AttendanceStatus, Event, Pupitre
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


async def load_playability_status(session: AsyncSession, event: Event) -> str | None:
    """Aggregate playability status for an event ("playable"/"uncertain"/"not_playable")."""
    pupitre_result = await session.execute(
        select(Pupitre)
        .where(col(Pupitre.fanfare_id) == event.fanfare_id)
        .options(selectinload(Pupitre.instrument))
    )
    pupitres = list(pupitre_result.scalars().all())
    att_result = await session.execute(
        select(Attendance)
        .where(col(Attendance.event_id) == event.id)
        .options(selectinload(Attendance.musician))
    )
    attendances = list(att_result.scalars().all())
    result = compute_playability(pupitres, attendances)
    return result.status if result else None


async def _upcoming_states(
    session: AsyncSession, fanfare_id: UUID
) -> list[tuple[Event, bool]]:
    """Return a band's upcoming events, each with whether it is complete."""
    result = await session.execute(
        select(Event).where(
            col(Event.fanfare_id) == fanfare_id,
            upcoming_clause(datetime.now(UTC)),
        )
    )
    return [
        (event, is_complete(await load_playability_status(session, event)))
        for event in result.scalars().all()
    ]


async def resync_baselines(session: AsyncSession, fanfare_id: UUID) -> None:
    """Set the announced playability of a band's upcoming events to their
    current state."""
    for event, complete in await _upcoming_states(session, fanfare_id):
        event.notified_complete = complete
    await session.commit()


async def line_up_states(session: AsyncSession, fanfare_id: UUID) -> dict[UUID, bool]:
    """Return whether each upcoming event of a band is complete."""
    return {
        event.id: complete
        for event, complete in await _upcoming_states(session, fanfare_id)
    }


async def absorb_line_up_change(
    session: AsyncSession, fanfare_id: UUID, before: dict[UUID, bool]
) -> None:
    """Move the announced state of the events a board change flipped, so the
    feed says nothing about it.

    An event whose announced state already differed before the change has a
    flip from an answer still to announce. It is left to its pending check.
    """
    for event, complete in await _upcoming_states(session, fanfare_id):
        was = before.get(event.id)
        if was == event.notified_complete and complete != was:
            event.notified_complete = complete
    await session.commit()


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
