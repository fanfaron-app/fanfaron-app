"""Only the board sees a draft, until it publishes it."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import pytest
from sqlmodel import select

from fanfaron.models import (
    Activity,
    ConfirmationStatus,
    Event,
    EventAttachment,
    EventGroup,
    EventGroupOrganizer,
    EventSetlist,
    PendingNotification,
    Setlist,
)
from fanfaron.services.band_export import band_data
from fanfaron.services.export import build_export
from fanfaron.services.storage_quota import band_storage
from tests.factories import (
    EventFactory,
    EventOrganizerFactory,
    ExpenseFactory,
    FanfareFactory,
    MusicianFactory,
)
from tests.helpers import assert_refused, read_urls, readable, setup_member

SECRET = "Secret Parade"
SOON = timedelta(days=3)
HELD = "fanfaron.services.held_notifications"


async def _draft(session, fanfare, musician, start=None):
    """A confirmed draft on the public calendar, with a setlist and a file. The
    musician organizes it, and the group it is alone in."""
    group = EventGroup(fanfare_id=fanfare.id, name=f"{SECRET} weekend")
    setlist = Setlist(fanfare_id=fanfare.id, name="Street tunes")
    session.add_all([group, setlist])
    await session.flush()
    start = start or datetime.now(UTC) + SOON
    event = EventFactory(
        fanfare_id=fanfare.id,
        group_id=group.id,
        name=SECRET,
        start_date=start,
        end_date=start + timedelta(hours=2),
        confirmation_status=ConfirmationStatus.CONFIRMED.value,
        is_public=True,
        is_draft=True,
    )
    expense = ExpenseFactory(fanfare_id=fanfare.id, musician_id=musician.id)
    session.add_all([event, expense])
    await session.flush()
    session.add_all(
        [
            EventOrganizerFactory(event_id=event.id, musician_id=musician.id),
            EventGroupOrganizer(group_id=group.id, musician_id=musician.id),
            EventSetlist(event_id=event.id, setlist_id=setlist.id),
            EventAttachment(
                event_id=event.id,
                filename="event.pdf",
                original_name="a.pdf",
                content_type="application/pdf",
                size=10,
            ),
        ]
    )
    await session.commit()
    return SimpleNamespace(event=event, group=group, setlist=setlist, expense=expense)


@pytest.mark.parametrize("start", [SOON, -SOON], ids=["ahead", "over"])
async def test_no_route_shows_a_draft_to_a_musician(
    api_client, async_session, fake_redis, start
):
    """Every route that reads leaves it out, for its own organizer too: by its
    name, its group's name and its id. The same routes show it once it is
    published."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    gig = await _draft(async_session, fanfare, musician, datetime.now(UTC) + start)
    urls = read_urls(fanfare, user, musician, gig)

    async def showing() -> set[str]:
        """The routes whose answer tells of the event."""
        found = set()
        for url in urls:
            # A link preview repeats the address it is asked for.
            text = readable(await api_client.get(url)).replace(
                url.removeprefix("/api/link-preview"), ""
            )
            if SECRET in text or str(gig.event.id) in text:
                found.add(url)

        return found

    assert await showing() == set()

    gig.event.is_draft = False
    async_session.add(gig.event)
    await async_session.commit()
    assert len(await showing()) >= 10


async def test_the_calendars_and_the_table_leave_the_drafts_out_for_the_board(
    api_client, async_session, fake_redis
):
    """A calendar can be shared, and nobody answers a draft."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    gig = await _draft(async_session, fanfare, musician)
    urls = [
        url
        for url in read_urls(fanfare, user, musician, gig)
        if "/calendar/" in url or ".ics" in url or "attendance-matrix" in url
    ]

    assert len(urls) >= 5
    for url in urls:
        assert SECRET not in readable(await api_client.get(url)), url


async def test_an_organizer_off_the_board_cannot_change_a_draft(
    api_client, async_session, fake_redis
):
    """The routes answer as for an event that does not exist."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    gig = await _draft(async_session, fanfare, musician)
    url = f"/api/fanfare/{fanfare.slug}/events/{gig.event.id}"

    for method, path, body in (
        ("PATCH", "", {"name": "Gig"}),
        ("PUT", "/attendance", {"status": "PRESENT"}),
        ("POST", "/setlists", {"setlist_id": str(gig.setlist.id)}),
        ("PATCH", "/attachments", {"attachment_ids": []}),
    ):
        response = await api_client.request(method, url + path, json=body)
        assert_refused(response, 404, "not_found")

    response = await api_client.post(f"{url}/publish")
    assert_refused(response, 403, "forbidden", "Board members only")


async def test_the_board_prepares_a_draft(
    api_client, async_session, fake_redis, debounced
):
    """It creates it in a group, edits it and its setlists, and reads it. The
    feed stays empty and nobody is notified."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    gig = await _draft(async_session, fanfare, musician)
    base = f"/api/fanfare/{fanfare.slug}"
    created = await api_client.post(
        f"{base}/events",
        json={
            "name": "Spring Concert",
            "start_date": (datetime.now(UTC) + SOON).isoformat(),
            "group_id": str(gig.group.id),
            "is_draft": True,
        },
    )
    url = f"{base}/events/{created.json()['id']}"
    edited = await api_client.patch(url, json={"confirmation_status": "CONFIRMED"})
    attached = await api_client.post(
        f"{url}/setlists", json={"setlist_id": str(gig.setlist.id)}
    )
    page = (await api_client.get(url)).json()
    group = (await api_client.get(f"{base}/event-groups/{gig.group.id}")).json()
    groups = (await api_client.get(f"{base}/event-groups")).json()
    await debounced.settle(async_session)

    assert (created.status_code, edited.status_code) == (201, 200)
    assert attached.status_code == 201
    assert page["event"]["is_draft"] is True
    assert page["event"]["confirmation_status"] == "CONFIRMED"
    assert page["event"]["group"]["id"] == str(gig.group.id)
    assert page["can_edit"] is True
    assert {page["previous_event_id"], page["next_event_id"]} == {
        str(gig.event.id),
        None,
    }
    assert [event["is_draft"] for event in group["events"]] == [True, True]
    assert groups[0]["event_count"] == 2
    for model in (Activity, PendingNotification):
        assert (await async_session.execute(select(model))).first() is None


async def test_the_board_moves_a_draft_between_groups(
    api_client, async_session, fake_redis
):
    """A draft is offered among the events to add to a group, and can be taken
    out of it. A group is kept while it holds a draft."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    gig = await _draft(async_session, fanfare, musician)
    tour = EventGroup(fanfare_id=fanfare.id, name="Tour")
    async_session.add(tour)
    await async_session.flush()
    live = EventFactory(fanfare_id=fanfare.id, group_id=tour.id)
    async_session.add(live)
    await async_session.commit()
    url = f"/api/fanfare/{fanfare.slug}/event-groups/{tour.id}"

    offered = (await api_client.get(f"{url}/candidates")).json()
    added = await api_client.post(
        f"{url}/events", json={"event_ids": [str(gig.event.id)]}
    )
    left = await api_client.delete(f"{url}/events/{live.id}")
    kept = await api_client.get(url)
    emptied = await api_client.delete(f"{url}/events/{gig.event.id}")

    assert [(item["name"], item["is_draft"]) for item in offered] == [(SECRET, True)]
    assert (added.status_code, left.status_code) == (204, 204)
    assert [event["name"] for event in kept.json()["events"]] == [SECRET]
    assert emptied.status_code == 204
    assert (await api_client.get(url)).status_code == 404


async def test_nobody_answers_a_draft_nor_cancels_it(
    api_client, async_session, fake_redis
):
    """Not even the board, which files no claim for it either."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    gig = await _draft(async_session, fanfare, musician)
    base = f"/api/fanfare/{fanfare.slug}"
    url = f"{base}/events/{gig.event.id}"

    for path in ("/attendance", f"/attendance/{musician.id}"):
        response = await api_client.put(url + path, json={"status": "PRESENT"})
        assert_refused(response, 404, "not_found")

    claim = await api_client.post(
        f"{base}/expenses", data={"event_id": str(gig.event.id), "amount": "1200"}
    )
    assert_refused(claim, 404, "not_found")
    cancelled = await api_client.patch(url, json={"confirmation_status": "CANCELLED"})
    assert cancelled.status_code == 422


@pytest.mark.parametrize("everywhere", [True, False], ids=["all bands", "one band"])
@pytest.mark.parametrize("period", ["upcoming", "ended"])
async def test_the_board_lists_the_drafts_on_demand(
    api_client, async_session, fake_redis, period, everywhere
):
    """They show among the others, and alone when the list asks for nothing
    else. An app that does not know the drafts gets none. They clash with
    nothing. A deleted draft shows among the deleted events only."""
    fanfare, user, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    other = FanfareFactory()
    async_session.add(other)
    await async_session.flush()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=other.id))
    start = datetime.now(UTC) + (SOON if period == "upcoming" else -SOON)
    dates = {"start_date": start, "end_date": start + timedelta(hours=1)}
    gone = {"deleted_at": datetime.now(UTC)}
    async_session.add_all(
        [
            EventFactory(fanfare_id=fanfare.id, name="Draft", is_draft=True, **dates),
            EventFactory(
                fanfare_id=fanfare.id, name="Gone", is_draft=True, **gone, **dates
            ),
            EventFactory(fanfare_id=fanfare.id, name="Here", **dates),
            EventFactory(fanfare_id=other.id, name="Elsewhere", **dates),
            EventFactory(fanfare_id=other.id, name="Theirs", is_draft=True, **dates),
        ]
    )
    await async_session.commit()
    url = "/api/auth/events" if everywhere else f"/api/fanfare/{fanfare.slug}/events"

    async def listed(status: str | None) -> dict[str, dict]:
        """The events of the list, by name."""
        params = {"filter": period} | ({"status": status} if status else {})
        response = await api_client.get(url, params=params)
        return {item["name"]: item for item in response.json()["items"]}

    usual = {"Here"} | ({"Elsewhere"} if everywhere else set())
    every = await listed("PENDING,CONFIRMED,DRAFT")

    assert every.keys() == usual | {"Draft"}
    assert every["Draft"]["is_draft"] is True
    assert every["Draft"]["conflicts"] == []
    assert "Draft" not in str(every["Here"]["conflicts"])
    assert (await listed("DRAFT")).keys() == {"Draft"}
    assert (await listed("DELETED")).keys() == {"Gone"}
    assert (await listed(None)).keys() == usual


@pytest.mark.parametrize("hidden", ["is_draft", "deleted_at"])
async def test_a_hidden_event_does_not_keep_its_group_going(
    api_client, async_session, fake_redis, hidden
):
    """Its group's past event stays with the events over in the board's agenda,
    as in everyone's."""
    fanfare, _user, _musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    tour = EventGroup(fanfare_id=fanfare.id, name="Tour")
    async_session.add(tour)
    await async_session.flush()
    now = datetime.now(UTC)
    async_session.add_all(
        [
            EventFactory(
                fanfare_id=fanfare.id,
                group_id=tour.id,
                name="Over",
                start_date=now - SOON,
            ),
            EventFactory(
                fanfare_id=fanfare.id,
                group_id=tour.id,
                name="Hidden",
                start_date=now + SOON,
                **{hidden: True if hidden == "is_draft" else now},
            ),
        ]
    )
    await async_session.commit()

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/events",
        params={"filter": "upcoming", "status": "PENDING,CONFIRMED,DRAFT"},
    )

    names = [item["name"] for item in response.json()["items"]]
    assert names == (["Hidden"] if hidden == "is_draft" else [])


@pytest.mark.parametrize("over", [False, True], ids=["ahead", "over"])
async def test_the_band_hears_of_a_draft_once_published(
    api_client, async_session, fake_redis, debounced, over
):
    """It hears of a new event once, even when it is confirmed and when two
    board members publish it. The feed shows it. Nobody is notified of an event
    already over."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    start = datetime.now(UTC) + (-SOON if over else SOON)
    gig = await _draft(async_session, fanfare, musician, start)
    url = f"/api/fanfare/{fanfare.slug}/events/{gig.event.id}"

    with (
        patch(f"{HELD}.notify_event_created", new_callable=AsyncMock) as created,
        patch(f"{HELD}.notify_event_confirmed", new_callable=AsyncMock) as confirmed,
    ):
        published = await api_client.post(f"{url}/publish")
        again = await api_client.post(f"{url}/publish")
        await debounced.settle(async_session)

    page = (await api_client.get(url)).json()
    assert (published.status_code, again.status_code) == (204, 204)
    assert page["event"]["is_draft"] is False
    assert page["event"]["confirmation_status"] == "CONFIRMED"
    assert created.await_count == (0 if over else 1)
    confirmed.assert_not_awaited()
    entries = (await async_session.execute(select(Activity))).scalars().all()
    assert [entry.actor_id for entry in entries] == [user.id]


async def test_a_deleted_draft_comes_back_as_a_draft(
    api_client, async_session, fake_redis, debounced
):
    """Nobody is notified of either. A deleted draft cannot be published."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    gig = await _draft(async_session, fanfare, musician)
    url = f"/api/fanfare/{fanfare.slug}/events/{gig.event.id}"

    deleted = await api_client.delete(url)
    page = (await api_client.get(url)).json()
    published = await api_client.post(f"{url}/publish")
    restored = await api_client.post(f"{url}/restore")
    after = (await api_client.get(url)).json()

    assert (deleted.status_code, restored.status_code) == (204, 204)
    assert page["event"]["deleted_at"] is not None
    assert_refused(published, 404, "not_found")
    assert (after["event"]["deleted_at"], after["event"]["is_draft"]) == (None, True)
    held = (await async_session.execute(select(PendingNotification))).first()
    assert held is None


async def test_a_draft_in_the_exports_and_the_storage(
    api_client, async_session, fake_redis
):
    """The band's export holds it, marked as a draft, with its group. Its files
    count. The export of its organizer does not tell of it."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    gig = await _draft(async_session, fanfare, musician)

    mine = str(await build_export(async_session, user))
    data, _files = await band_data(async_session, fanfare, datetime.now(UTC))

    assert SECRET not in mine
    assert [event["is_draft"] for event in data["events"]] == [True]
    assert str(gig.group.id) in str(data)
    assert (await band_storage(async_session, fanfare)).used == 10


async def test_the_files_of_a_draft(api_client, async_session, fake_redis):
    """The board removes one."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    gig = await _draft(async_session, fanfare, musician)
    url = f"/api/fanfare/{fanfare.slug}/events/{gig.event.id}"
    attachment = (await api_client.get(url)).json()["attachments"][0]

    removed = await api_client.delete(f"{url}/attachments/{attachment['id']}")

    assert removed.status_code == 204
    found = await async_session.execute(select(Event).where(Event.id == gig.event.id))
    assert found.first() is None
