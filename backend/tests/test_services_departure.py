from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.models import (
    Attendance,
    AttendanceNotice,
    AttendanceStatus,
    InvitationOutcome,
)
from fanfaron.services.account import close_account
from fanfaron.services.departure import drop_upcoming_answers
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    UserFactory,
)
from tests.helpers import person_columns

NOW = datetime(2026, 11, 19, 18, 0, tzinfo=UTC)

# What closing an account does with each column that points at a user or a
# musician. The user row stays as a tombstone with its personal fields
# cleared: a row kept with its link points at nobody.
CLOSING = {
    "client_version.user_id": "deleted",
    "pushsubscription.user_id": "deleted",
    "invitationlink.created_by": "deleted",
    "fanfare.demo_owner_id": "deleted with the demo band",
    "musician.user_id": "anonymised: the membership ends, the user row is cleared",
    "invitation.user_id": "anonymised: declined if waiting, address cleared",
    "attendance.musician_id": "kept: past answers stay, answers to come go",
    "attendance_notice.musician_id": "deleted with the answers to come",
    "notificationpreference.musician_id": "kept: a setting of the membership",
    "event_organizer.musician_id": "kept: the band's event",
    "event_group_organizer.musician_id": "kept: the band's group",
    "expense.musician_id": "kept: the band's accounts",
    "announcement.author_id": "kept: the band's announcement",
    "announcement_read_receipt.musician_id": "kept: the band's announcement",
    "piece_arranger.musician_id": "kept: the band's sheet music",
    "invitation.musician_id": "kept: the band's invitation",
    "invitation.invited_by_id": "kept: the band's invitation",
    "activity.actor_id": "kept: the band's activity feed",
    "activity.musician_id": "kept: the band's activity feed",
    "activity.visible_to_user_id": "kept: the band's activity feed",
    "band_export.requested_by_user_id": "kept: the band's archive",
    "subscription.payer_user_id": "kept: billing record, its subscription ends",
    "mandate.signed_by_user_id": "kept: billing record, kept ten years",
    "terms_acceptance.user_id": "kept: billing record, kept ten years",
    "payment.initiated_by_user_id": "kept: billing record, kept ten years",
    "subscription_amount.set_by_user_id": "kept: billing record, kept ten years",
}


async def _band(session: AsyncSession):
    """A band with two members."""
    fanfare = FanfareFactory()
    leaving_user, staying_user = UserFactory(), UserFactory()
    session.add_all([fanfare, leaving_user, staying_user])
    await session.commit()
    leaving = MusicianFactory(user_id=leaving_user.id, fanfare_id=fanfare.id)
    staying = MusicianFactory(user_id=staying_user.id, fanfare_id=fanfare.id)
    session.add_all([leaving, staying])
    await session.commit()
    return fanfare, leaving_user, leaving, staying


async def _answers(session: AsyncSession, musician_id) -> set:
    """The ids of the events the musician answered."""
    rows = await session.execute(
        select(Attendance.event_id).where(Attendance.musician_id == musician_id)
    )
    return set(rows.scalars().all())


async def _events(session: AsyncSession, fanfare_id, musicians):
    """A past event, one going on, an all-day one today and an upcoming one,
    each answered by every musician given."""
    past = EventFactory(fanfare_id=fanfare_id, start_date=NOW - timedelta(days=3))
    started = EventFactory(fanfare_id=fanfare_id, start_date=NOW - timedelta(hours=1))
    today = EventFactory(
        fanfare_id=fanfare_id,
        start_date=NOW.replace(hour=0),
        all_day=True,
    )
    upcoming = EventFactory(fanfare_id=fanfare_id, start_date=NOW + timedelta(days=3))
    session.add_all([past, started, today, upcoming])
    await session.commit()
    session.add_all(
        [
            AttendanceFactory(event_id=event.id, musician_id=musician.id)
            for event in (past, started, today, upcoming)
            for musician in musicians
        ]
    )
    await session.commit()
    return past, started, today, upcoming


async def test_leaving_drops_only_the_answers_to_come(async_session: AsyncSession):
    """The answers to the events still to come go; the past and the events
    going on keep theirs, and so does everybody else."""
    fanfare, _, leaving, staying = await _band(async_session)
    past, started, today, upcoming = await _events(
        async_session, fanfare.id, [leaving, staying]
    )

    dropped = await drop_upcoming_answers(async_session, [leaving.id], NOW)
    await async_session.commit()

    assert set(dropped) == {today.id, upcoming.id}
    assert await _answers(async_session, leaving.id) == {past.id, started.id}
    assert await _answers(async_session, staying.id) == {
        past.id,
        started.id,
        today.id,
        upcoming.id,
    }


async def test_leaving_drops_a_pending_notice_of_the_board(
    async_session: AsyncSession,
):
    """Nobody tells a member who left that the board changed their answer to
    an event still to come."""
    fanfare, _, leaving, _ = await _band(async_session)
    past, _, _, upcoming = await _events(async_session, fanfare.id, [leaving])
    async_session.add_all(
        [
            AttendanceNotice(
                event_id=event.id,
                musician_id=leaving.id,
                status_before=AttendanceStatus.NOT_ANSWERED,
                change_id=uuid4(),
            )
            for event in (past, upcoming)
        ]
    )
    await async_session.commit()

    await drop_upcoming_answers(async_session, [leaving.id], NOW)
    await async_session.commit()

    notices = await async_session.execute(select(AttendanceNotice.event_id))
    assert set(notices.scalars().all()) == {past.id}


def test_closing_an_account_handles_every_link_to_a_person():
    """A new column that points at a user or a musician fails here until
    closing an account deletes it, anonymises it, or says why it stays."""
    assert CLOSING.keys() == person_columns()
    for column, what in CLOSING.items():
        assert what.startswith(("deleted", "anonymised", "kept: ")), column


async def test_closing_an_account_drops_its_answers_to_come(
    async_session: AsyncSession, fake_redis, debounced
):
    """Closing an account is leaving every band at once."""
    fanfare, leaving_user, leaving, _ = await _band(async_session)
    upcoming = EventFactory(
        fanfare_id=fanfare.id, start_date=datetime.now(UTC) + timedelta(days=3)
    )
    async_session.add(upcoming)
    await async_session.commit()
    async_session.add(AttendanceFactory(event_id=upcoming.id, musician_id=leaving.id))
    await async_session.commit()

    await close_account(async_session, fake_redis, leaving_user)

    assert await _answers(async_session, leaving.id) == set()
    assert debounced.queued == [
        ("evaluate_event_notification_impl", (str(upcoming.id),))
    ]


async def test_closing_an_account_declines_its_invitations(
    async_session: AsyncSession, fake_redis, debounced
):
    """The invitations still waiting are declined, and no invitation keeps the
    address it was sent to."""
    user = UserFactory(email="ana@example.com")
    waiting_band, joined_band = FanfareFactory(), FanfareFactory()
    async_session.add_all([user, waiting_band, joined_band])
    await async_session.commit()
    waiting = InvitationFactory(
        user_id=user.id, fanfare_id=waiting_band.id, identifier="ana@example.com"
    )
    accepted = InvitationFactory(
        user_id=user.id,
        fanfare_id=joined_band.id,
        identifier="ana@example.com",
        resolved_at=datetime.now(UTC),
        outcome=InvitationOutcome.ACCEPTED,
    )
    async_session.add_all([waiting, accepted])
    await async_session.commit()

    await close_account(async_session, fake_redis, user)

    await async_session.refresh(waiting)
    await async_session.refresh(accepted)
    assert waiting.outcome == InvitationOutcome.DECLINED
    assert accepted.outcome == InvitationOutcome.ACCEPTED
    assert waiting.identifier is None
    assert accepted.identifier is None


async def test_a_failed_commit_keeps_the_avatar_of_a_closing_account(
    async_session: AsyncSession, fake_redis, storage_dir, failing_commit
):
    """The avatar stays when the closing of the account is not saved."""
    user = UserFactory(avatar="ana.jpg")
    async_session.add(user)
    await async_session.commit()
    (storage_dir / "ana.jpg").write_bytes(b"img")
    failing_commit()

    with pytest.raises(RuntimeError):
        await close_account(async_session, fake_redis, user)

    assert (storage_dir / "ana.jpg").exists()
