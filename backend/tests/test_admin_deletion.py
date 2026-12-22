# The billing fixtures come from the service tests, and pytest finds them by
# their names here.
# ruff: noqa: F811
"""What a deletion in the backoffice takes with it."""

from datetime import UTC, date, datetime

import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlmodel import select

from fanfaron.main import app
from fanfaron.models import (
    AnnouncementAttachment,
    EndReason,
    EventAttachment,
    EventGroup,
    EventGroupAttachment,
    Expense,
    ExpenseAttachment,
    Fanfare,
    Musician,
    Subscription,
    SubscriptionStatus,
    User,
)
from tests.factories import (
    AnnouncementFactory,
    EventFactory,
    ExpenseFactory,
    FanfareFactory,
    MusicianFactory,
    UserFactory,
)
from tests.test_admin_forms import VIEWS
from tests.test_services_billing import (  # noqa: F401
    billing_launched,
    free_band,
    now,
    prices,
    subscribe_debit,
)

# The backoffice refuses a change sent from another site.
SAME_SITE = {"Origin": "http://test", "Sec-Fetch-Site": "same-origin"}


@pytest.fixture
def backoffice(monkeypatch, db_session_maker):
    """The backoffice, on the test's database."""
    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    for view in VIEWS:
        monkeypatch.setattr(view, "session_maker", db_session_maker)

    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
async def band(db_session_maker, storage_dirs):
    """A band with a logo, an event in a group, a claim and an announcement,
    each with a stored file."""
    fanfare = FanfareFactory(logo="logo.png")
    user = UserFactory(avatar="avatar.png")
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    group = EventGroup(fanfare_id=fanfare.id, name="Tour")
    event = EventFactory(
        fanfare_id=fanfare.id,
        group_id=group.id,
        start_date=datetime(2027, 3, 6, 18, tzinfo=UTC),
    )
    expense = ExpenseFactory(
        fanfare_id=fanfare.id, event_id=event.id, musician_id=musician.id
    )
    announcement = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    files = {
        "event": EventAttachment(event_id=event.id, position=0, **_file("event.pdf")),
        "event-group": EventGroupAttachment(
            group_id=group.id, position=0, **_file("group.pdf")
        ),
        "expense": ExpenseAttachment(expense_id=expense.id, **_file("receipt.pdf")),
        "announcement": AnnouncementAttachment(
            announcement_id=announcement.id, position=0, **_file("news.pdf")
        ),
    }
    async with db_session_maker() as session:
        for rows in (
            [fanfare, user],
            [musician, group],
            [event],
            [expense, announcement],
            list(files.values()),
        ):
            session.add_all(rows)
            await session.flush()

        await session.commit()

    for name in ("logo.png", "avatar.png"):
        (storage_dirs.public / name).write_bytes(b"x")

    for attachment in files.values():
        (storage_dirs.private / attachment.filename).write_bytes(b"x")

    return {
        "fanfare": fanfare,
        "user": user,
        "musician": musician,
        "group": group,
        "event": event,
        "expense": expense,
        "announcement": announcement,
        **{f"{kind}-attachment": row for kind, row in files.items()},
    }


def _file(name):
    """The file columns of an attachment named `name`."""
    return {
        "filename": name,
        "original_name": name,
        "content_type": "application/pdf",
    }


def _stored(storage_dirs):
    """The names of every stored file."""
    return {
        path.name
        for directory in (storage_dirs.public, storage_dirs.private)
        for path in directory.iterdir()
    }


async def _delete(backoffice, identity, row):
    """Delete a row from its backoffice list."""
    async with backoffice as client:
        return await client.delete(
            f"/admin/{identity}/delete?pks={row.id}", headers=SAME_SITE
        )


@pytest.mark.parametrize(
    ("identity", "gone"),
    [
        ("event-attachment", "event.pdf"),
        ("event-group-attachment", "group.pdf"),
        ("expense-attachment", "receipt.pdf"),
        ("announcement-attachment", "news.pdf"),
        ("expense", "receipt.pdf"),
        ("announcement", "news.pdf"),
    ],
)
async def test_a_deleted_row_takes_its_file_with_it(
    backoffice, band, storage_dirs, identity, gone
):
    """Deleting an attachment, a claim or an announcement in the backoffice
    deletes its stored file, and only that one."""
    before = _stored(storage_dirs)

    await _delete(backoffice, identity, band[identity])

    assert _stored(storage_dirs) == before - {gone}


async def test_a_deleted_event_is_deleted_as_in_the_app(
    backoffice, band, storage_dirs, db_session_maker
):
    """Deleting an event in the backoffice keeps its claims with the event's
    day, and drops the group it empties. Both their files go."""
    await _delete(backoffice, "event", band["event"])

    async with db_session_maker() as session:
        expense = await session.get_one(Expense, band["expense"].id)
        group = await session.get(EventGroup, band["group"].id)

    assert expense.event_id is None
    assert expense.spent_on == date(2027, 3, 6)
    assert group is None
    assert {"event.pdf", "group.pdf"}.isdisjoint(_stored(storage_dirs))
    assert "receipt.pdf" in _stored(storage_dirs)


async def test_a_deleted_band_is_purged(
    backoffice, band, storage_dirs, db_session_maker
):
    """Deleting a band in the backoffice purges it as its scheduled deletion
    does: its rows, its files and its logo. Its members' accounts stay."""
    await _delete(backoffice, "fanfare", band["fanfare"])

    async with db_session_maker() as session:
        fanfares = (await session.execute(select(Fanfare))).all()
        users = (await session.execute(select(User))).all()

    assert fanfares == []
    assert len(users) == 1
    assert _stored(storage_dirs) == {"avatar.png"}


async def test_a_deleted_band_stops_paying(
    backoffice, free_band, now, mollie_fake, db_session_maker
):
    """Deleting a band in the backoffice ends its subscription first, as when
    the board asks for the deletion: nobody pays for a band that is gone."""
    async with db_session_maker() as session:
        subscription = await subscribe_debit(session, free_band, now)

    await _delete(backoffice, "fanfare", free_band.fanfare)

    async with db_session_maker() as session:
        ended = await session.get_one(Subscription, subscription.id)

    assert ended.status is SubscriptionStatus.ENDED
    assert ended.end_reason is EndReason.BAND_DELETED


@pytest.mark.parametrize("identity", ["user", "musician"])
async def test_people_cannot_be_deleted_in_the_backoffice(
    backoffice, band, db_session_maker, identity
):
    """The backoffice deletes neither an account nor a musician: the app keeps
    their announcements and claims when they leave."""
    response = await _delete(backoffice, identity, band[identity])

    async with db_session_maker() as session:
        musicians = (await session.execute(select(Musician))).all()

    assert response.status_code == 403
    assert len(musicians) == 1


async def test_the_groups_are_listed(backoffice, band):
    """The backoffice lists the event groups with their band."""
    async with backoffice as client:
        response = await client.get("/admin/event-group/list")

    assert "Tour" in response.text
    assert band["fanfare"].name in response.text
