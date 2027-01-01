"""A deleted event leaves the band, until the board restores it or it is
erased."""

import io
import zipfile
from contextlib import asynccontextmanager
from datetime import UTC, date, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlalchemy import create_engine, func, text, update
from sqlalchemy import event as sa_event
from sqlalchemy.exc import OperationalError
from sqlmodel import col, select

from fanfaron import tasks
from fanfaron.admin import EventAdmin
from fanfaron.deleted_events import WITH_DELETED_EVENTS
from fanfaron.models import (
    Attendance,
    ConfirmationStatus,
    Event,
    EventAttachment,
    EventGroup,
    EventGroupAttachment,
    EventSetlist,
    Expense,
    HeldTopic,
    MusicianRole,
    PendingNotification,
    Setlist,
)
from fanfaron.services.activity import record_event_created
from fanfaron.services.band_export import band_data
from fanfaron.services.deletion import purge_fanfare
from fanfaron.services.event_deletion import erased_on, purge_deleted_events
from fanfaron.services.export import build_export
from fanfaron.services.storage_quota import band_storage
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    EventOrganizerFactory,
    ExpenseFactory,
    FanfareFactory,
    MusicianFactory,
    UserFactory,
)
from tests.helpers import assert_refused, setup_member
from tests.routes import api_routes

SECRET = "Secret Parade"
SOON = timedelta(days=3)
PDF = {"original_name": "a.pdf", "content_type": "application/pdf", "size": 10}


async def _gig(session, fanfare, user, musician, start, files=None):
    """An event with something of every kind: a group, an answer, an
    organizer, a setlist, files, a claim and an entry in the feed."""
    group = EventGroup(fanfare_id=fanfare.id, name=f"{SECRET} weekend")
    setlist = Setlist(fanfare_id=fanfare.id, name="Street tunes")
    session.add_all([group, setlist])
    await session.flush()
    event = EventFactory(
        fanfare_id=fanfare.id,
        group_id=group.id,
        name=SECRET,
        start_date=start,
        end_date=start + timedelta(hours=2),
        confirmation_status=ConfirmationStatus.CONFIRMED.value,
        is_public=True,
    )
    session.add(event)
    await session.flush()
    expense = ExpenseFactory(
        fanfare_id=fanfare.id, event_id=event.id, musician_id=musician.id
    )
    session.add_all(
        [
            AttendanceFactory(event_id=event.id, musician_id=musician.id),
            EventOrganizerFactory(event_id=event.id, musician_id=musician.id),
            EventSetlist(event_id=event.id, setlist_id=setlist.id),
            EventAttachment(event_id=event.id, filename="event.pdf", **PDF),
            EventGroupAttachment(group_id=group.id, filename="group.pdf", **PDF),
            expense,
        ]
    )
    record_event_created(session, event=event, actor_id=user.id)
    await session.commit()
    if files is not None:
        for name in ("event.pdf", "group.pdf"):
            (files / name).write_bytes(b"x")

    return SimpleNamespace(event=event, group=group, setlist=setlist, expense=expense)


async def _mark_deleted(session, event, ago=timedelta()):
    """Delete an event, some time ago."""
    event.deleted_at = datetime.now(UTC) - ago
    session.add(event)
    await session.commit()


def _readable(response) -> str:
    """The text of a response, a spreadsheet's included."""
    if not response.content.startswith(b"PK"):
        return response.text

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return "".join(archive.read(name).decode() for name in archive.namelist())


def _read_urls(fanfare, user, musician, gig) -> list[str]:
    """The address of every route that reads the app, filled with the rows of
    the band. The ids of other kinds of rows are left out."""
    ids = {
        "slug": fanfare.slug,
        "event_id": gig.event.id,
        "group_id": gig.group.id,
        "setlist_id": gig.setlist.id,
        "expense_id": gig.expense.id,
        "letter": "e",
        "code": gig.event.share_code,
        "path:path": f"fanfare/{fanfare.slug}/events/{gig.event.id}",
    }
    tokens = {
        "/calendar/fanfare": musician.calendar_token,
        "/calendar/user": user.calendar_token,
        "/calendar/public": fanfare.public_calendar_token,
    }
    urls = []
    for route in api_routes():
        if route.method != "GET":
            continue

        token = next((t for p, t in tokens.items() if route.path.startswith(p)), None)
        path = route.path
        for name, value in {**ids, "token": token}.items():
            if value is not None:
                path = path.replace(f"{{{name}}}", str(value))

        if "{" not in path:
            urls.append(f"/api{path}")

    lists = [url for url in urls if url.endswith(("/events", "/attendance-matrix"))]
    return [
        *urls,
        *(f"{url}?filter={period}" for url in lists for period in ("past", "all")),
        *(
            f"{url}?status=PENDING,CONFIRMED,CANCELLED,DELETED&filter=all"
            for url in lists
        ),
    ]


@pytest.mark.parametrize("start", [SOON, -SOON], ids=["ahead", "over"])
async def test_no_route_shows_a_deleted_event_to_a_musician(
    api_client, async_session, fake_redis, start
):
    """Every route that reads leaves it out, for its own organizer too: by its
    name, its group's name and its id. The same routes show it before."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    gig = await _gig(async_session, fanfare, user, musician, datetime.now(UTC) + start)
    urls = _read_urls(fanfare, user, musician, gig)

    async def showing() -> set[str]:
        """The routes whose answer tells of the event."""
        found = set()
        for url in urls:
            # A link preview repeats the address it is asked for.
            text = _readable(await api_client.get(url)).replace(
                url.removeprefix("/api/link-preview"), ""
            )
            if SECRET in text or str(gig.event.id) in text:
                found.add(url)

        return found

    before = await showing()
    await _mark_deleted(async_session, gig.event)

    assert len(before) >= 15
    # The account's own data keeps the answer its owner gave.
    assert {url for url in await showing() if "export" not in url} == set()


async def test_a_deleted_event_is_not_found_by_its_routes(
    api_client, async_session, fake_redis
):
    """Even the board cannot change a deleted event. The routes answer as for
    an event that does not exist."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    gig = await _gig(async_session, fanfare, user, musician, datetime.now(UTC) + SOON)
    await _mark_deleted(async_session, gig.event)
    url = f"/api/fanfare/{fanfare.slug}/events/{gig.event.id}"

    for method, path, body in (
        ("PATCH", "", {"name": "Gig"}),
        ("DELETE", "", None),
        ("PUT", "/attendance", {"status": "ABSENT"}),
        ("PUT", f"/attendance/{musician.id}", {"status": "ABSENT"}),
        ("POST", "/setlists", {"setlist_id": str(gig.setlist.id)}),
        ("PATCH", "/attachments", {"attachment_ids": []}),
    ):
        response = await api_client.request(method, url + path, json=body)
        assert_refused(response, 404, "not_found")


async def test_the_board_reads_a_deleted_event(api_client, async_session, fake_redis):
    """Its page gives the answers, says until when the event can be restored,
    and offers no edit. Its short link still leads there."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    gig = await _gig(async_session, fanfare, user, musician, datetime.now(UTC) + SOON)
    await _mark_deleted(async_session, gig.event)
    path = f"/fanfare/{fanfare.slug}/events/{gig.event.id}"

    page = (await api_client.get(f"/api{path}")).json()
    link = await api_client.get(f"/api/share-links/e/{gig.event.share_code}")

    assert page["event"]["confirmation_status"] == "CONFIRMED"
    assert page["event"]["erased_on"] == str(erased_on(gig.event.deleted_at))
    assert page["event"]["conflicts"] == []
    assert page["can_edit"] is False
    assert [a["status"] for a in page["attendances"]] == ["PRESENT"]
    assert link.json() == {"path": path}


@pytest.mark.parametrize("period", ["upcoming", "ended"])
@pytest.mark.parametrize("everywhere", [True, False], ids=["all bands", "one band"])
async def test_the_board_lists_the_deleted_events_on_demand(
    api_client, async_session, fake_redis, period, everywhere
):
    """They show among the others, whatever their status was, and alone when
    the list asks for nothing else. They clash with nothing."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    other = FanfareFactory()
    async_session.add(other)
    await async_session.flush()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=other.id))
    start = datetime.now(UTC) + (SOON if period == "upcoming" else -SOON)
    dates = {"start_date": start, "end_date": start + timedelta(hours=1)}
    gone = EventFactory(
        fanfare_id=fanfare.id, name="Gone", confirmation_status="CANCELLED", **dates
    )
    async_session.add_all(
        [
            gone,
            EventFactory(fanfare_id=fanfare.id, name="Here", **dates),
            EventFactory(fanfare_id=fanfare.id, name="Off", **dates),
            EventFactory(fanfare_id=other.id, name="Elsewhere", **dates),
            EventFactory(
                fanfare_id=other.id,
                name="Not mine to see",
                deleted_at=datetime.now(UTC),
                **dates,
            ),
        ]
    )
    await async_session.commit()
    off = (
        await async_session.execute(select(Event).where(Event.name == "Off"))
    ).scalar_one()
    off.confirmation_status = "CANCELLED"
    await _mark_deleted(async_session, gone)
    url = "/api/auth/events" if everywhere else f"/api/fanfare/{fanfare.slug}/events"

    async def listed(status: str) -> dict[str, dict]:
        """The events of the list, by name."""
        response = await api_client.get(
            url, params={"status": status, "filter": period, "through": str(gone.id)}
        )
        return {item["name"]: item for item in response.json()["items"]}

    every = await listed("PENDING,CONFIRMED,DELETED")
    alone = await listed("DELETED")

    assert every.keys() == {"Gone", "Here"} | ({"Elsewhere"} if everywhere else set())
    assert every["Gone"]["deleted_at"] is not None
    assert every["Gone"]["conflicts"] == []
    assert every["Here"]["deleted_at"] is None
    assert alone.keys() == {"Gone"}


@pytest.mark.parametrize("status", ["GONE", " , ", "deleted"])
async def test_a_list_asking_for_no_known_status_falls_back(
    api_client, async_session, fake_redis, status
):
    """A musician off the board who asks for the deleted events gets none.
    Unknown statuses give the usual list."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    start = datetime.now(UTC) + SOON
    gone = EventFactory(
        fanfare_id=fanfare.id, start_date=start, deleted_at=datetime.now(UTC)
    )
    async_session.add_all(
        [gone, EventFactory(fanfare_id=fanfare.id, name="Here", start_date=start)]
    )
    await async_session.commit()

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/events", params={"status": status}
    )

    expected = [] if status == "deleted" else ["Here"]
    assert [item["name"] for item in response.json()["items"]] == expected


async def test_a_page_reaches_a_deleted_event(api_client, async_session, fake_redis):
    """A first page grows up to the deleted event asked for, counting the
    deleted ones before it."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    now = datetime.now(UTC)
    events = [
        EventFactory(
            fanfare_id=fanfare.id,
            name=str(day),
            start_date=now + timedelta(days=day),
            deleted_at=now if day % 2 else None,
        )
        for day in range(1, 6)
    ]
    async_session.add_all(events)
    await async_session.commit()

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/events",
        params={
            "status": "PENDING,CONFIRMED,DELETED",
            "limit": 1,
            "through": str(events[2].id),
        },
    )

    assert [item["name"] for item in response.json()["items"]] == ["1", "2", "3"]


async def test_a_restored_event_comes_back_as_it_was(
    api_client, async_session, fake_redis
):
    """Its answers, its group, its setlist, its files and its claims come back
    with it. The claims go by its day again."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    gig = await _gig(async_session, fanfare, user, musician, datetime.now(UTC) + SOON)
    base = f"/api/fanfare/{fanfare.slug}"
    url = f"{base}/events/{gig.event.id}"
    claim = f"{base}/expenses/{gig.expense.id}"
    before = [(await api_client.get(address)).json() for address in (url, claim)]

    deleted = await api_client.delete(url)
    hidden = (await api_client.get(claim)).json()
    no_event = await api_client.get(f"{base}/expenses", params={"event_id": "none"})
    restored = await api_client.post(f"{url}/restore")
    again = await api_client.post(f"{url}/restore")
    after = [(await api_client.get(address)).json() for address in (url, claim)]

    assert (deleted.status_code, restored.status_code) == (204, 204)
    assert hidden["event_id"] is None
    assert hidden["spent_on"] is not None
    assert [item["id"] for item in no_event.json()["items"]] == [str(gig.expense.id)]
    assert after == before
    # Two board members may tap at the same time.
    assert again.status_code == 204


async def test_only_the_board_restores_an_event(api_client, async_session, fake_redis):
    """Its organizer cannot."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    gig = await _gig(async_session, fanfare, user, musician, datetime.now(UTC) + SOON)
    await _mark_deleted(async_session, gig.event)

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/events/{gig.event.id}/restore"
    )

    assert_refused(response, 403, "forbidden", "Board members only")


async def test_a_claim_edited_meanwhile_goes_back_to_its_event(
    api_client, async_session, fake_redis
):
    """The form shows no event then. The claim keeps its link all the same,
    and the day typed until the event is back."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    gig = await _gig(async_session, fanfare, user, musician, datetime.now(UTC) + SOON)
    base = f"/api/fanfare/{fanfare.slug}"
    await api_client.delete(f"{base}/events/{gig.event.id}")

    edited = await api_client.patch(
        f"{base}/expenses/{gig.expense.id}",
        data={"amount": "1200", "spent_on": "2027-01-02"},
    )
    await api_client.post(f"{base}/events/{gig.event.id}/restore")
    after = (await api_client.get(f"{base}/expenses/{gig.expense.id}")).json()

    assert (edited.json()["event_id"], edited.json()["spent_on"]) == (
        None,
        "2027-01-02",
    )
    assert (after["event_id"], after["spent_on"]) == (str(gig.event.id), None)
    assert after["amount"] == 1200


@pytest.mark.parametrize("late", [False, True], ids=["at once", "later"])
async def test_a_restoration_is_told_to_who_heard_of_the_deletion(
    api_client, async_session, fake_redis, debounced, late
):
    """An event restored at once reaches nobody. Restored once the deletion
    was told, it is told too."""
    fanfare, user, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    event = EventFactory(fanfare_id=fanfare.id, start_date=datetime.now(UTC) + SOON)
    async_session.add(event)
    await async_session.commit()
    url = f"/api/fanfare/{fanfare.slug}/events/{event.id}"

    held = "fanfaron.services.held_notifications"
    with (
        patch(f"{held}.notify_event_deleted", new_callable=AsyncMock) as deleted,
        patch(f"{held}.notify_event_restored", new_callable=AsyncMock) as restored,
    ):
        await api_client.delete(url)
        if late:
            await debounced.settle(async_session)

        await api_client.post(f"{url}/restore")
        await debounced.settle(async_session)

    assert (deleted.await_count, restored.await_count) == ((1, 1) if late else (0, 0))
    if late:
        _session, event_id, _mention, fanfare_id, actor = restored.await_args.args
        assert (event_id, fanfare_id, actor) == (event.id, fanfare.id, user.id)


async def test_an_event_deleted_over_before_it_was_told_reaches_nobody(
    api_client, async_session, fake_redis, debounced
):
    """Nobody hears of a past event entered by mistake, then deleted."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    start = datetime.now(UTC) - SOON
    url = f"/api/fanfare/{fanfare.slug}/events"
    created = await api_client.post(
        url, json={"name": "Gig", "start_date": start.isoformat()}
    )
    await api_client.delete(f"{url}/{created.json()['id']}")

    with patch(
        "fanfaron.services.held_notifications.notify_event_deleted",
        new_callable=AsyncMock,
    ) as deleted:
        await debounced.settle(async_session)

    deleted.assert_not_awaited()


async def test_a_status_changed_just_before_the_deletion_is_told_once_restored(
    api_client, async_session, fake_redis, debounced
):
    """The band hears of the deletion only. Once the event is back, it hears
    that it is cancelled, and not that it is restored."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    event = EventFactory(
        fanfare_id=fanfare.id,
        start_date=datetime.now(UTC) + SOON,
        confirmation_status=ConfirmationStatus.CONFIRMED.value,
    )
    async_session.add(event)
    await async_session.commit()
    url = f"/api/fanfare/{fanfare.slug}/events/{event.id}"

    held = "fanfaron.services.held_notifications"
    with (
        patch(f"{held}.notify_event_deleted", new_callable=AsyncMock) as deleted,
        patch(f"{held}.notify_event_cancelled", new_callable=AsyncMock) as cancelled,
        patch(f"{held}.notify_event_restored", new_callable=AsyncMock) as restored,
    ):
        await api_client.patch(url, json={"confirmation_status": "CANCELLED"})
        await api_client.delete(url)
        await debounced.settle(async_session)
        deleted.assert_awaited_once()
        cancelled.assert_not_awaited()

        await api_client.post(f"{url}/restore")
        await debounced.settle(async_session)

    cancelled.assert_awaited_once()
    restored.assert_not_awaited()


async def test_a_claim_holds_its_event_until_it_is_filed(
    api_client, async_session, fake_redis, db_engine, db_url
):
    """The board cannot delete the event between the check and the claim: the
    claim would show no event and no day. SQLite has one writer at a time."""
    if async_session.get_bind().dialect.name != "postgresql":
        pytest.skip("SQLite does not lock rows")

    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    event = EventFactory(fanfare_id=fanfare.id)
    async_session.add(event)
    await async_session.commit()
    other = create_engine(db_url.replace("+asyncpg", "+psycopg"))
    refused = []

    def delete_event(_conn, _cursor, sql, *_args) -> None:
        """Try to delete the event just before the claim is written."""
        if "INSERT INTO expense " not in sql:
            return

        with other.connect() as connection:
            connection.execute(text("SET lock_timeout = '100ms'"))
            with pytest.raises(OperationalError) as error:
                connection.execute(
                    update(Event)
                    .where(col(Event.id) == event.id)
                    .values(deleted_at=datetime.now(UTC))
                )

        refused.append(error)

    sa_event.listen(db_engine.sync_engine, "before_cursor_execute", delete_event)
    try:
        response = await api_client.post(
            f"/api/fanfare/{fanfare.slug}/expenses",
            data={"event_id": str(event.id), "amount": "1200"},
        )
    finally:
        sa_event.remove(db_engine.sync_engine, "before_cursor_execute", delete_event)
        other.dispose()

    assert response.status_code == 201
    assert len(refused) == 1


def test_an_event_can_be_restored_until_the_end_of_its_last_day():
    """The day is the one in Paris: 23:30 UTC is already the next day there."""
    assert erased_on(datetime(2027, 1, 1, 12, tzinfo=UTC)) == date(2027, 1, 8)
    assert erased_on(datetime(2027, 1, 1, 23, 30, tzinfo=UTC)) == date(2027, 1, 9)


async def _count(session, model) -> int:
    """How many rows a table has, deleted events included."""
    statement = select(func.count()).select_from(model)
    return await session.scalar(statement.execution_options(**WITH_DELETED_EVENTS))


async def test_a_deleted_event_is_erased_after_its_last_day(
    async_session, private_storage_dir, monkeypatch
):
    """The job erases it with its answers, its group and their files. Its claim
    stays with the event's day, and no notice waits for it."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.flush()
    user, musician = await _someone(async_session, fanfare)
    start = datetime(2027, 1, 10, 12, tzinfo=UTC)
    gig = await _gig(async_session, fanfare, user, musician, start, private_storage_dir)
    live = EventFactory(fanfare_id=fanfare.id)
    async_session.add_all(
        [
            live,
            PendingNotification(
                topic=HeldTopic.EVENT_CREATED,
                subject_id=gig.event.id,
                change_id=user.id,
                actor_user_id=user.id,
            ),
        ]
    )
    gig.event.deleted_at = datetime(2027, 1, 1, 12, tzinfo=UTC)
    await async_session.commit()

    on_last_day = datetime(2027, 1, 8, 22, tzinfo=UTC)
    assert await purge_deleted_events(async_session, on_last_day) == 0
    assert await _count(async_session, Event) == 2

    @asynccontextmanager
    async def test_session():
        """The test session."""
        yield async_session

    monkeypatch.setattr(tasks, "async_session", test_session)
    night = datetime(2027, 1, 9, 3, 40, tzinfo=UTC)
    with patch.object(tasks, "datetime", SimpleNamespace(now=lambda _tz: night)):
        await tasks.purge_deleted_events_impl()
        await tasks.purge_deleted_events_impl()

    for model in (Attendance, EventGroup, PendingNotification, EventAttachment):
        assert await _count(async_session, model) == 0

    assert await _count(async_session, Event) == 1
    assert list(private_storage_dir.iterdir()) == []
    expense = (await async_session.execute(select(Expense))).scalar_one()
    await async_session.refresh(expense)
    assert (expense.event_id, expense.spent_on) == (None, date(2027, 1, 10))


async def _someone(session, fanfare):
    """A board member of the band, with an account."""
    musician = MusicianFactory(fanfare_id=fanfare.id, role=MusicianRole.BOARD)
    user = UserFactory()
    session.add(user)
    await session.flush()
    musician.user_id = user.id
    session.add(musician)
    await session.flush()
    return user, musician


async def test_an_event_restored_as_the_job_runs_is_not_erased(async_session):
    """The job reads each event again before it erases it."""
    now = datetime.now(UTC)
    fanfare = FanfareFactory()
    event = EventFactory(fanfare_id=fanfare.id, deleted_at=now - timedelta(days=30))
    async_session.add(fanfare)
    await async_session.flush()
    async_session.add(event)
    await async_session.commit()
    execute = async_session.execute
    seen = []

    async def restored_after_the_list(statement, *args, **kwargs):
        """Restore the event once the job has listed it."""
        result = await execute(statement, *args, **kwargs)
        seen.append(statement)
        if len(seen) == 1:
            result = SimpleNamespace(scalars=result.scalars)
            event.deleted_at = None
            frozen = result.scalars().all()
            await async_session.flush()
            return SimpleNamespace(scalars=lambda: SimpleNamespace(all=lambda: frozen))

        return result

    with patch.object(async_session, "execute", restored_after_the_list):
        assert await purge_deleted_events(async_session, now) == 0

    assert await _count(async_session, Event) == 1


async def test_a_deleted_event_in_the_exports_and_the_storage(async_session):
    """The band's export leaves it out with its group, and its files no longer
    count. The export of an account still tells the answer given."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.flush()
    user, musician = await _someone(async_session, fanfare)
    gig = await _gig(async_session, fanfare, user, musician, datetime.now(UTC) + SOON)
    used = (await band_storage(async_session, fanfare)).used
    await _mark_deleted(async_session, gig.event)

    # Each export reads the rows anew, as in a request of its own.
    mine = str(await build_export(async_session, user))
    async_session.expunge_all()
    data, _files = await band_data(async_session, fanfare, datetime.now(UTC))

    assert SECRET not in str(data)
    assert str(gig.event.id) not in str(data)
    assert (await band_storage(async_session, fanfare)).used == used - 10
    assert mine.count(f"'{SECRET}'") == 3


async def test_a_purged_band_takes_the_files_of_its_deleted_events(
    async_session, private_storage_dir
):
    """No file is left behind."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.flush()
    user, musician = await _someone(async_session, fanfare)
    start = datetime.now(UTC) + SOON
    gig = await _gig(async_session, fanfare, user, musician, start, private_storage_dir)
    await _mark_deleted(async_session, gig.event)

    await purge_fanfare(async_session, fanfare)

    assert list(private_storage_dir.iterdir()) == []


async def test_the_backoffice_finds_the_deleted_events(async_session):
    """Its own sessions ask for them, for every query."""
    async with EventAdmin.session_maker() as session:
        assert session.info == WITH_DELETED_EVENTS

    fanfare = FanfareFactory()
    event = EventFactory(fanfare_id=fanfare.id, deleted_at=datetime.now(UTC))
    async_session.add(fanfare)
    await async_session.flush()
    async_session.add(event)
    await async_session.commit()
    found = select(Event.id).where(col(Event.id) == event.id)

    assert (await async_session.execute(found)).first() is None
    async_session.sync_session.info.update(WITH_DELETED_EVENTS)
    assert (await async_session.execute(found)).first() is not None
