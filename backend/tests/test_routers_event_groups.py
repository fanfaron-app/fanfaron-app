from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid7

import pytest
from icalendar import Calendar
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.models import (
    Attendance,
    AttendanceStatus,
    Event,
    EventGroup,
    EventGroupAttachment,
    EventGroupOrganizer,
    EventType,
    MusicianRole,
)
from fanfaron.services.band_export import band_data
from fanfaron.services.calendar import (
    build_fanfare_calendar,
    build_public_calendar,
    build_user_calendar,
)
from fanfaron.services.event_listing import whole_groups_index_limit
from tests import files
from tests.factories import (
    AttendanceFactory,
    EventFactory,
    EventOrganizerFactory,
    ExpenseFactory,
    FanfareFactory,
    MusicianFactory,
    UserFactory,
)
from tests.helpers import setup_member


async def _group(session: AsyncSession, fanfare_id, name="Carnival") -> EventGroup:
    """A group of the band, with no event yet."""
    group = EventGroup(fanfare_id=fanfare_id, name=name)
    session.add(group)
    await session.commit()
    return group


async def _event(
    session: AsyncSession,
    fanfare_id,
    name: str,
    days: float,
    group: EventGroup | None = None,
    **fields,
) -> Event:
    """An event of two hours, `days` from now."""
    start = datetime.now(UTC) + timedelta(days=days)
    event = EventFactory(
        fanfare_id=fanfare_id,
        name=name,
        start_date=start,
        end_date=start + timedelta(hours=2),
        group_id=group.id if group is not None else None,
        **fields,
    )
    session.add(event)
    await session.commit()
    return event


async def _group_ids(session: AsyncSession, fanfare_id) -> set:
    """The ids of the band's groups still there."""
    rows = await session.execute(
        select(EventGroup.id).where(EventGroup.fanfare_id == fanfare_id)
    )
    return set(rows.scalars().all())


def _names(response) -> list[str]:
    """The names of the events of a page."""
    return [item["name"] for item in response.json()["items"]]


# --- The event form puts an event in a group ---


async def test_create_an_event_in_a_new_group(api_client, async_session, fake_redis):
    """A new group is made with the event, under the name typed, trimmed."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    base = f"/api/fanfare/{fanfare.slug}"

    created = await api_client.post(
        f"{base}/events",
        json={
            "name": "Morning parade",
            "start_date": "2027-02-13T10:00:00Z",
            "new_group_name": "  Dunkirk carnival ",
        },
    )

    assert created.status_code == 201
    detail = await api_client.get(f"{base}/events/{created.json()['id']}")
    assert detail.json()["event"]["group"]["name"] == "Dunkirk carnival"


async def test_create_an_event_in_a_group(api_client, async_session, fake_redis):
    """An event joins a group of the band."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Morning parade", 3, group)
    base = f"/api/fanfare/{fanfare.slug}"

    created = await api_client.post(
        f"{base}/events",
        json={
            "name": "Evening concert",
            "start_date": "2027-02-13T20:00:00Z",
            "group_id": str(group.id),
        },
    )

    detail = await api_client.get(f"{base}/events/{created.json()['id']}")
    assert detail.json()["event"]["group"] == {"id": str(group.id), "name": "Carnival"}


async def test_an_event_with_no_group_says_so(api_client, async_session, fake_redis):
    """The page of an event out of any group has no group."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    event = await _event(async_session, fanfare.id, "Rehearsal", 2)

    detail = await api_client.get(f"/api/fanfare/{fanfare.slug}/events/{event.id}")

    assert detail.json()["event"]["group"] is None


@pytest.mark.parametrize("method", ["post", "patch"])
async def test_a_group_to_join_or_to_make_not_both(
    api_client, async_session, fake_redis, method
):
    """Sending both a group and the name of a new one is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    event = await _event(async_session, fanfare.id, "Rehearsal", 2)
    base = f"/api/fanfare/{fanfare.slug}"
    body = {"group_id": None, "new_group_name": "Carnival"}

    if method == "post":
        response = await api_client.post(
            f"{base}/events",
            json={**body, "group_id": str(uuid7()), "start_date": "2027-02-13T10:00Z"},
        )
    else:
        response = await api_client.patch(f"{base}/events/{event.id}", json=body)

    assert response.status_code == 422


async def test_a_new_group_needs_a_name(api_client, async_session, fake_redis):
    """A name of spaces only is no name."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    event = await _event(async_session, fanfare.id, "Rehearsal", 2)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"new_group_name": "   "},
    )

    assert response.status_code == 422
    assert response.json()["code"] == "name_required"


async def test_an_event_cannot_join_the_group_of_another_band(
    api_client, async_session, fake_redis
):
    """The group of another band is not found."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    group = await _group(async_session, other.id)
    await _event(async_session, other.id, "Their parade", 3, group)
    event = await _event(async_session, fanfare.id, "Rehearsal", 2)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"group_id": str(group.id)},
    )

    assert response.status_code == 404


async def test_moving_the_last_event_of_a_group_deletes_it(
    api_client, async_session, fake_redis
):
    """A group left with no event goes; the new one is made."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    old = await _group(async_session, fanfare.id, "Old")
    event = await _event(async_session, fanfare.id, "Parade", 3, old)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{event.id}",
        json={"new_group_name": "New"},
    )

    assert response.status_code == 200
    groups = await _group_ids(async_session, fanfare.id)
    assert old.id not in groups
    assert groups == {UUID(response.json()["group"]["id"])}
    assert response.json()["group"]["name"] == "New"


async def test_taking_an_event_out_keeps_a_group_with_others(
    api_client, async_session, fake_redis
):
    """The group keeps its other events."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)
    concert = await _event(async_session, fanfare.id, "Concert", 3.5, group)

    await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{concert.id}", json={"group_id": None}
    )

    kept = await async_session.get(Event, concert.id, populate_existing=True)
    assert kept is not None
    assert kept.group_id is None
    assert await _group_ids(async_session, fanfare.id) == {group.id}


async def test_taking_the_last_event_out_deletes_the_group(
    api_client, async_session, fake_redis
):
    """A group with no event left is deleted."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)

    await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{parade.id}", json={"group_id": None}
    )

    assert await _group_ids(async_session, fanfare.id) == set()


async def test_choosing_the_same_group_keeps_it(api_client, async_session, fake_redis):
    """Saving the group an event is already in changes nothing."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{parade.id}",
        json={"group_id": str(group.id)},
    )

    assert response.status_code == 200
    assert await _group_ids(async_session, fanfare.id) == {group.id}


async def test_an_organizer_cannot_change_the_group(
    api_client, async_session, fake_redis
):
    """Groups are the board's: an organizer edits their event, not its group."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    event = await _event(async_session, fanfare.id, "Parade", 3)
    async_session.add(EventOrganizerFactory(event_id=event.id, musician_id=musician.id))
    await async_session.commit()
    url = f"/api/fanfare/{fanfare.slug}/events/{event.id}"

    refused = await api_client.patch(url, json={"new_group_name": "Carnival"})
    renamed = await api_client.patch(url, json={"name": "Big parade"})

    assert refused.status_code == 403
    assert renamed.status_code == 200


async def test_deleting_the_last_event_of_a_group_hides_it(
    api_client, async_session, fake_redis
):
    """The group shows while an event is left in it, and comes back with its
    event."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)
    concert = await _event(async_session, fanfare.id, "Concert", 3.5, group)
    base = f"/api/fanfare/{fanfare.slug}"

    async def listed() -> list[tuple[str, int]]:
        """The groups of the band, with their number of events."""
        groups = (await api_client.get(f"{base}/event-groups")).json()
        return [(item["name"], item["event_count"]) for item in groups]

    await api_client.delete(f"{base}/events/{parade.id}")
    assert await listed() == [("Carnival", 1)]

    await api_client.delete(f"{base}/events/{concert.id}")
    assert await listed() == []
    page = await api_client.get(f"{base}/event-groups/{group.id}")
    assert page.status_code == 404
    detail = (await api_client.get(f"{base}/events/{concert.id}")).json()
    assert detail["event"]["group"] is None

    await api_client.post(f"{base}/events/{concert.id}/restore")
    assert await listed() == [("Carnival", 1)]


async def test_a_group_left_with_a_deleted_event_comes_back_with_it(
    api_client, async_session, fake_redis
):
    """Taking the last event out of a group keeps the group while a deleted
    event may come back to it."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)
    concert = await _event(async_session, fanfare.id, "Concert", 3.5, group)
    base = f"/api/fanfare/{fanfare.slug}"

    await api_client.delete(f"{base}/events/{parade.id}")
    await api_client.delete(f"{base}/event-groups/{group.id}/events/{concert.id}")
    await api_client.post(f"{base}/events/{parade.id}/restore")

    page = (await api_client.get(f"{base}/event-groups/{group.id}")).json()
    assert [event["name"] for event in page["events"]] == ["Parade"]


# --- The lists ---


async def test_a_list_row_names_its_group(api_client, async_session, fake_redis):
    """Each row says the group of its event, or none."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)
    await _event(async_session, fanfare.id, "Rehearsal", 4)

    items = (await api_client.get(f"/api/fanfare/{fanfare.slug}/events")).json()[
        "items"
    ]

    assert [item["group"] for item in items] == [
        {"id": str(group.id), "name": "Carnival"},
        None,
    ]


async def test_a_group_under_way_stays_whole_below_today(
    api_client, async_session, fake_redis
):
    """Its event over shows with the ones to come, not with the events over."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id, "Tour")
    await _event(async_session, fanfare.id, "Rennes", -1, group)
    await _event(async_session, fanfare.id, "Brest", 1, group)
    await _event(async_session, fanfare.id, "Old rehearsal", -2)
    base = f"/api/fanfare/{fanfare.slug}/events"

    upcoming = await api_client.get(base)
    ended = await api_client.get(f"{base}?filter=ended")

    assert _names(upcoming) == ["Rennes", "Brest"]
    assert _names(ended) == ["Old rehearsal"]


async def test_the_attendance_table_takes_each_event_on_its_own(
    api_client, async_session, fake_redis
):
    """Only the agenda keeps a group going on whole below Today: the table
    shows its event over with the events over."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id, "Tour")
    await _event(async_session, fanfare.id, "Rennes", -1, group)
    await _event(async_session, fanfare.id, "Brest", 1, group)
    base = f"/api/fanfare/{fanfare.slug}/attendance-matrix"

    upcoming = (await api_client.get(base)).json()["events"]
    ended = (await api_client.get(f"{base}?filter=ended")).json()["events"]

    assert [event["name"] for event in upcoming] == ["Brest"]
    assert [event["name"] for event in ended] == ["Rennes"]


async def test_a_group_whose_last_event_is_cancelled_is_over(
    api_client, async_session, fake_redis
):
    """A cancelled event still to come does not keep its group below Today."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id, "Tour")
    await _event(async_session, fanfare.id, "Rennes", -1, group)
    await _event(
        async_session, fanfare.id, "Brest", 1, group, confirmation_status="CANCELLED"
    )

    ended = await api_client.get(f"/api/fanfare/{fanfare.slug}/events?filter=ended")

    assert _names(ended) == ["Rennes"]


async def test_an_event_over_in_a_group_going_on_clashes_with_nothing(
    api_client, async_session, fake_redis
):
    """Shown below Today with its group, an event over still clashes with
    nothing, in the band's agenda and in the agenda of all my bands, even
    with an event of another band still going on."""
    fanfare, user, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=other.id))
    await async_session.commit()
    group = await _group(async_session, fanfare.id, "Tour")
    rennes = await _event(async_session, fanfare.id, "Rennes", -1, group)
    await _event(async_session, fanfare.id, "Brest", 1, group)
    async_session.add(
        EventFactory(
            fanfare_id=other.id,
            name="Their camp",
            start_date=rennes.start_date - timedelta(hours=1),
            end_date=datetime.now(UTC) + timedelta(days=1),
        )
    )
    await async_session.commit()

    band = (await api_client.get(f"/api/fanfare/{fanfare.slug}/events")).json()
    mine = (await api_client.get("/api/auth/events")).json()

    assert {item["name"]: item["conflicts"] for item in band["items"]}["Rennes"] == []
    assert {item["name"]: item["conflicts"] for item in mine["items"]}["Rennes"] == []


async def test_a_page_holds_every_event_of_the_groups_it_reaches(
    api_client, async_session, fake_redis
):
    """A page grows to the last event of its groups, and of the groups it then
    reaches; the next page starts after them."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    tour = await _group(async_session, fanfare.id, "Tour")
    carnival = await _group(async_session, fanfare.id, "Carnival")
    await _event(async_session, fanfare.id, "Rehearsal 1", 1)
    await _event(async_session, fanfare.id, "Rennes", 2, tour)
    await _event(async_session, fanfare.id, "Parade", 3, carnival)
    await _event(async_session, fanfare.id, "Brest", 4, tour)
    await _event(async_session, fanfare.id, "Serenade", 5, carnival)
    await _event(async_session, fanfare.id, "Rehearsal 2", 6)
    base = f"/api/fanfare/{fanfare.slug}/events"

    first = await api_client.get(f"{base}?limit=2")
    cursor = first.json()["next_cursor"]
    second = await api_client.get(f"{base}?limit=2&cursor={cursor}")

    assert _names(first) == ["Rehearsal 1", "Rennes", "Parade", "Brest", "Serenade"]
    assert _names(second) == ["Rehearsal 2"]
    assert second.json()["next_cursor"] is None


async def test_a_page_of_events_over_holds_whole_groups(
    api_client, async_session, fake_redis
):
    """Going back in time, a page reaches the first event of its groups."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    tour = await _group(async_session, fanfare.id, "Tour")
    await _event(async_session, fanfare.id, "Brest", -2, tour)
    await _event(async_session, fanfare.id, "Rehearsal", -3)
    await _event(async_session, fanfare.id, "Rennes", -4, tour)
    await _event(async_session, fanfare.id, "Older", -5)

    page = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/events?filter=ended&limit=1"
    )

    assert _names(page) == ["Brest", "Rehearsal", "Rennes"]
    assert page.json()["next_cursor"] is not None


async def test_a_page_stops_at_events_the_list_leaves_out(
    api_client, async_session, fake_redis
):
    """A group's events outside the list, such as cancelled ones, do not grow
    the page."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    tour = await _group(async_session, fanfare.id, "Tour")
    await _event(async_session, fanfare.id, "Rennes", 1, tour)
    await _event(async_session, fanfare.id, "Rehearsal", 2)
    await _event(
        async_session, fanfare.id, "Brest", 3, tour, confirmation_status="CANCELLED"
    )

    page = await api_client.get(f"/api/fanfare/{fanfare.slug}/events?limit=1")

    assert _names(page) == ["Rennes"]


async def test_a_page_grows_no_further_than_the_cap(
    api_client, async_session, fake_redis, monkeypatch
):
    """A group too long for one page is cut, as an event too far is."""
    monkeypatch.setattr("fanfaron.services.event_listing.THROUGH_MAX", 2)
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    tour = await _group(async_session, fanfare.id, "Tour")
    for day in (1, 2, 3):
        await _event(async_session, fanfare.id, f"Stop {day}", day, tour)

    page = await api_client.get(f"/api/fanfare/{fanfare.slug}/events?limit=1")

    assert _names(page) == ["Stop 1"]


def test_an_index_page_holds_whole_groups(monkeypatch):
    """The list of all the bands pages by index, with the same rule."""
    a, b = uuid7(), uuid7()
    events = [
        SimpleNamespace(group_id=group) for group in (None, a, b, a, b, None, None)
    ]

    assert whole_groups_index_limit(events, 0, 2) == 5
    assert whole_groups_index_limit(events, 5, 1) == 1
    assert whole_groups_index_limit(events, 0, 1) == 1
    monkeypatch.setattr("fanfaron.services.event_listing.THROUGH_MAX", 3)
    assert whole_groups_index_limit(events, 0, 2) == 3


async def test_the_list_of_all_my_bands_holds_whole_groups(
    api_client, async_session, fake_redis
):
    """Across the bands, each row names its group, and a page holds every
    event of the groups it reaches."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    tour = await _group(async_session, fanfare.id, "Tour")
    await _event(async_session, fanfare.id, "Rennes", 1, tour)
    await _event(async_session, fanfare.id, "Rehearsal", 2)
    await _event(async_session, fanfare.id, "Brest", 3, tour)
    await _event(async_session, fanfare.id, "Later", 4)

    page = await api_client.get("/api/auth/events?limit=1")

    assert _names(page) == ["Rennes", "Rehearsal", "Brest"]
    assert page.json()["items"][0]["group"] == {"id": str(tour.id), "name": "Tour"}
    assert page.json()["items"][1]["group"] is None


async def test_the_events_over_of_all_my_bands_hold_whole_groups(
    api_client, async_session, fake_redis
):
    """The events over, across the bands, page by the same rule."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    tour = await _group(async_session, fanfare.id, "Tour")
    await _event(async_session, fanfare.id, "Brest", -2, tour)
    await _event(async_session, fanfare.id, "Rehearsal", -3)
    await _event(async_session, fanfare.id, "Rennes", -4, tour)

    page = await api_client.get("/api/auth/events?filter=ended&limit=1")

    assert _names(page) == ["Brest", "Rehearsal", "Rennes"]


# --- The groups ---


async def test_list_the_groups_latest_first(api_client, async_session, fake_redis):
    """Each group says its dates and its number of events; an empty one is
    left out."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    past = await _group(async_session, fanfare.id, "Carnival 2026")
    coming = await _group(async_session, fanfare.id, "Carnival 2027")
    await _group(async_session, fanfare.id, "Empty")
    first = await _event(async_session, fanfare.id, "Parade", 10, coming)
    last = await _event(async_session, fanfare.id, "Serenade", 11, coming)
    await _event(async_session, fanfare.id, "Old parade", -300, past)

    groups = (await api_client.get(f"/api/fanfare/{fanfare.slug}/event-groups")).json()

    assert [group["name"] for group in groups] == ["Carnival 2027", "Carnival 2026"]
    assert groups[0]["event_count"] == 2
    assert groups[0]["start_date"] == first.start_date.isoformat().replace(
        "+00:00", "Z"
    )
    assert groups[0]["end_date"] == last.end_date.isoformat().replace("+00:00", "Z")
    assert groups[0]["starts_all_day"] is False
    assert groups[0]["ends_all_day"] is False


async def test_a_group_shows_its_events_and_my_answers(
    api_client, async_session, fake_redis
):
    """The group's page lists its events in order, with my answer to each."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    await _event(
        async_session, fanfare.id, "Concert", 3.5, group, event_type=EventType.CONTRACT
    )
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)
    async_session.add(
        AttendanceFactory(
            event_id=parade.id,
            musician_id=musician.id,
            status=AttendanceStatus.PRESENT,
        )
    )
    await async_session.commit()

    detail = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}"
    )

    body = detail.json()
    assert body["name"] == "Carnival"
    assert [event["name"] for event in body["events"]] == ["Parade", "Concert"]
    assert [event["my_status"] for event in body["events"]] == ["PRESENT", None]
    assert body["events"][1]["event_type"] == "CONTRACT"
    assert body["events"][0]["group"] == {"id": str(group.id), "name": "Carnival"}


async def test_a_group_of_another_band_or_with_no_event_is_not_found(
    api_client, async_session, fake_redis
):
    """Only the band's groups with an event are found."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    empty = await _group(async_session, fanfare.id)
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    theirs = await _group(async_session, other.id)
    await _event(async_session, other.id, "Their parade", 3, theirs)
    base = f"/api/fanfare/{fanfare.slug}/event-groups"

    assert (await api_client.get(f"{base}/{empty.id}")).status_code == 404
    assert (await api_client.get(f"{base}/{theirs.id}")).status_code == 404


async def test_the_board_renames_a_group(api_client, async_session, fake_redis):
    """The new name is trimmed; a name of spaces is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)
    url = f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}"

    renamed = await api_client.patch(url, json={"name": " Carnival 2027 "})
    blank = await api_client.patch(url, json={"name": "  "})

    assert renamed.json() == {"id": str(group.id), "name": "Carnival 2027"}
    assert blank.status_code == 422
    assert blank.json()["code"] == "name_required"


async def test_deleting_a_group_keeps_its_events_and_answers(
    api_client, async_session, fake_redis
):
    """The events stay, out of any group, with their answers."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)
    async_session.add(AttendanceFactory(event_id=parade.id, musician_id=musician.id))
    await async_session.commit()

    response = await api_client.delete(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}"
    )

    assert response.status_code == 204
    assert await _group_ids(async_session, fanfare.id) == set()
    kept = await async_session.get(Event, parade.id, populate_existing=True)
    assert kept is not None
    assert kept.group_id is None
    answers = await async_session.execute(
        select(Attendance).where(col(Attendance.event_id) == parade.id)
    )
    assert len(answers.scalars().all()) == 1


async def test_a_musician_neither_renames_nor_deletes_a_group(
    api_client, async_session, fake_redis
):
    """Neither the board nor an organizer of the group: no change."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)
    url = f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}"

    assert (await api_client.patch(url, json={"name": "Mine"})).status_code == 403
    assert (await api_client.delete(url)).status_code == 403
    assert (await api_client.get(url)).status_code == 200


async def test_the_event_calendar_file_names_its_group(
    api_client, async_session, fake_redis
):
    """The .ics of one event names it after its group, and gives its type."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id, "Dunkirk carnival")
    parade = await _event(
        async_session, fanfare.id, "Parade", 3, group, event_type=EventType.CONTRACT
    )

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/events/{parade.id}/export.ics"
    )

    assert "SUMMARY:Dunkirk carnival · Parade" in response.text
    # The reader is French.
    assert "DESCRIPTION:Contrat" in response.text


# --- The calendar feeds and the export ---


async def test_the_band_feed_names_the_group_then_the_type(async_session):
    """An event shows after its group's name; the description gives its type,
    when it has one."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()
    group = await _group(async_session, fanfare.id, "Dunkirk carnival")
    await _event(
        async_session, fanfare.id, "Parade", 3, group, event_type=EventType.CONTRACT
    )
    await _event(async_session, fanfare.id, "Serenade", 4, group)
    await _event(async_session, fanfare.id, "Rehearsal", 5)

    feed = (await build_fanfare_calendar(async_session, fanfare, "en")).to_ical()

    entries = Calendar.from_ical(feed).walk("VEVENT")
    assert sorted(str(entry.get("summary")) for entry in entries) == [
        "Dunkirk carnival · Parade",
        "Dunkirk carnival · Serenade",
        "Rehearsal",
    ]
    descriptions = [entry.get("description") for entry in entries]
    assert [str(text) for text in descriptions if text] == ["Contract"]


async def test_the_public_calendar_does_not_name_the_group(async_session):
    """The public calendar says the name, the dates and the place only."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()
    group = await _group(async_session, fanfare.id, "Private tour")
    await _event(
        async_session,
        fanfare.id,
        "Parade",
        3,
        group,
        is_public=True,
        confirmation_status="CONFIRMED",
    )

    feed = (await build_public_calendar(async_session, fanfare)).to_ical()

    assert b"Private tour" not in feed


async def test_my_feed_names_the_group(async_session):
    """The feed of the events I come to names their group too."""
    fanfare = FanfareFactory()
    user = UserFactory()
    async_session.add_all([fanfare, user])
    await async_session.commit()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    group = await _group(async_session, fanfare.id, "Dunkirk carnival")
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)
    async_session.add(AttendanceFactory(event_id=parade.id, musician_id=musician.id))
    await async_session.commit()

    feed = (await build_user_calendar(async_session, user)).to_ical()

    assert "SUMMARY:Dunkirk carnival · Parade".encode() in feed


async def test_the_export_holds_the_groups(async_session):
    """The export lists the groups, and each event says its group."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()
    group = await _group(async_session, fanfare.id, "Dunkirk carnival")
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)
    rehearsal = await _event(async_session, fanfare.id, "Rehearsal", 4)

    data, _files = await band_data(async_session, fanfare, datetime.now(UTC))

    assert [row["name"] for row in data["event_groups"]] == ["Dunkirk carnival"]
    groups = {row["id"]: row["group_id"] for row in data["events"]}
    assert groups == {str(parade.id): str(group.id), str(rehearsal.id): None}


# --- Notes, files and organizers ---


async def _organize_group(session: AsyncSession, group: EventGroup, musician) -> None:
    """Make the musician an organizer of the group."""
    session.add(EventGroupOrganizer(group_id=group.id, musician_id=musician.id))
    await session.commit()


async def _organize_event(session: AsyncSession, event: Event, musician) -> None:
    """Make the musician an organizer of the event."""
    session.add(EventOrganizerFactory(event_id=event.id, musician_id=musician.id))
    await session.commit()


async def test_a_musician_reads_the_notes_but_not_the_private_ones(
    api_client, async_session, fake_redis
):
    """The private notes are stripped for a musician who does not edit the
    group; its organizers are listed to all."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id)
    group.notes = "Bus at 7 am"
    group.private_notes = "Fee: 2,400 euros"
    await _event(async_session, fanfare.id, "Parade", 3, group)
    someone = UserFactory()
    async_session.add(someone)
    await async_session.commit()
    other = MusicianFactory(user_id=someone.id, fanfare_id=fanfare.id)
    async_session.add(other)
    await async_session.commit()
    await _organize_group(async_session, group, other)

    body = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}")
    ).json()

    assert body["notes"] == "Bus at 7 am"
    assert body["private_notes"] is None
    assert [o["musician_id"] for o in body["organizers"]] == [str(other.id)]
    assert body["can_edit"] is False
    assert body["can_manage"] is False
    assert musician.id != other.id


async def test_an_organizer_reads_the_private_notes_and_edits_the_group(
    api_client, async_session, fake_redis
):
    """An organizer of the group reads its private notes and edits its notes,
    but names no organizer."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id)
    group.private_notes = "Fee: 2,400 euros"
    await _event(async_session, fanfare.id, "Parade", 3, group)
    await _organize_group(async_session, group, musician)
    url = f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}"

    body = (await api_client.get(url)).json()
    edited = await api_client.patch(
        url, json={"notes": "  Bus at 7 am ", "private_notes": "  "}
    )
    naming = await api_client.patch(url, json={"organizer_ids": [str(musician.id)]})

    assert body["private_notes"] == "Fee: 2,400 euros"
    assert body["can_edit"] is True
    assert body["can_manage"] is False
    assert edited.status_code == 200
    await async_session.refresh(group)
    assert group.notes == "Bus at 7 am"
    assert group.private_notes is None
    assert naming.status_code == 403


async def test_an_organizer_deletes_the_group(api_client, async_session, fake_redis):
    """An organizer of the group deletes it, as the board does: its events stay."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id)
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)
    await _organize_group(async_session, group, musician)

    response = await api_client.delete(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}"
    )

    assert response.status_code == 204
    assert await _group_ids(async_session, fanfare.id) == set()
    await async_session.refresh(parade)
    assert parade.group_id is None


async def test_a_musician_does_not_edit_a_group(api_client, async_session, fake_redis):
    """Neither the board nor an organizer of the group: no edit."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}", json={"notes": "Mine"}
    )

    assert response.status_code == 403


async def test_the_board_names_the_organizers(api_client, async_session, fake_redis):
    """The board names them among the line-up, once each, and can name none."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)
    url = f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}"

    named = await api_client.patch(
        url, json={"organizer_ids": [str(musician.id), str(musician.id)]}
    )
    stranger = await api_client.patch(url, json={"organizer_ids": [str(uuid7())]})
    body = (await api_client.get(url)).json()

    assert named.status_code == 200
    assert stranger.status_code == 400
    assert [o["musician_id"] for o in body["organizers"]] == [str(musician.id)]
    assert body["can_manage"] is True


async def test_an_organizer_of_the_group_edits_its_events(
    api_client, async_session, fake_redis
):
    """An organizer of a group edits each of its events and reads their
    private notes, without organizing them."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id)
    parade = await _event(
        async_session, fanfare.id, "Parade", 3, group, private_notes="Stage 3"
    )
    outside = await _event(async_session, fanfare.id, "Rehearsal", 4)
    await _organize_group(async_session, group, musician)
    base = f"/api/fanfare/{fanfare.slug}/events"

    detail = (await api_client.get(f"{base}/{parade.id}")).json()
    renamed = await api_client.patch(f"{base}/{parade.id}", json={"name": "Big"})
    refused = await api_client.patch(f"{base}/{outside.id}", json={"name": "Mine"})

    assert detail["can_edit"] is True
    assert detail["event"]["private_notes"] == "Stage 3"
    assert renamed.status_code == 200
    assert refused.status_code == 403


async def test_who_moves_an_event_between_groups(api_client, async_session, fake_redis):
    """An organizer of a group puts in it the events they organize, takes any
    of its events out, and makes no group."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id, "Mine")
    await _event(async_session, fanfare.id, "Parade", 3, group)
    leaving = await _event(async_session, fanfare.id, "Concert", 3.5, group)
    theirs = await _event(async_session, fanfare.id, "Ball", 4)
    other = await _event(async_session, fanfare.id, "Rehearsal", 5)
    await _organize_group(async_session, group, musician)
    await _organize_event(async_session, theirs, musician)
    await _organize_event(async_session, other, musician)
    other_group = await _group(async_session, fanfare.id, "Theirs")
    kept = await _event(async_session, fanfare.id, "Fair", 6, other_group)
    await _organize_event(async_session, kept, musician)
    base = f"/api/fanfare/{fanfare.slug}/events"

    put_in = await api_client.patch(
        f"{base}/{theirs.id}", json={"group_id": str(group.id)}
    )
    taken_out = await api_client.patch(f"{base}/{leaving.id}", json={"group_id": None})
    made = await api_client.patch(f"{base}/{other.id}", json={"new_group_name": "New"})
    out_of_theirs = await api_client.patch(f"{base}/{kept.id}", json={"group_id": None})

    assert put_in.status_code == 200
    assert taken_out.status_code == 200
    assert made.status_code == 403
    assert out_of_theirs.status_code == 403


async def test_an_organizer_puts_in_the_group_only_the_events_they_organize(
    api_client, async_session, fake_redis
):
    """Putting another event in their group would give them rights on it."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)
    rehearsal = await _event(async_session, fanfare.id, "Rehearsal", 4)
    await _organize_group(async_session, group, musician)
    await _organize_event(async_session, rehearsal, musician)
    outsider = await _event(async_session, fanfare.id, "Ball", 5)
    url = f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/events"

    refused = await api_client.post(url, json={"event_ids": [str(outsider.id)]})
    added = await api_client.post(url, json={"event_ids": [str(rehearsal.id)]})

    assert refused.status_code == 403
    assert added.status_code == 204


async def test_an_organizer_takes_no_event_out_of_a_group_they_do_not_organize(
    api_client, async_session, fake_redis
):
    """Moving an event takes the right to take it out of its own group, as a
    change of group on the event does."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id, "Carnival")
    await _event(async_session, fanfare.id, "Parade", 3, group)
    await _organize_group(async_session, group, musician)
    other = await _group(async_session, fanfare.id, "Bergues")
    ball = await _event(async_session, fanfare.id, "Ball", 5, other)
    await _organize_event(async_session, ball, musician)

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/events",
        json={"event_ids": [str(ball.id)]},
    )

    assert response.status_code == 403
    assert await _group_ids(async_session, fanfare.id) == {group.id, other.id}


async def test_the_board_adds_events_and_empties_another_group(
    api_client, async_session, fake_redis, private_storage_dir
):
    """An event of another group moves; that group, left empty, goes with its
    files. An event already in the group stays."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id, "Carnival")
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)
    rehearsal = await _event(async_session, fanfare.id, "Rehearsal", 4)
    other = await _group(async_session, fanfare.id, "Bergues")
    ball = await _event(async_session, fanfare.id, "Ball", 5, other)
    async_session.add(
        EventGroupAttachment(
            group_id=other.id,
            filename="bergues.pdf",
            original_name="bergues.pdf",
            content_type="application/pdf",
        )
    )
    await async_session.commit()
    (private_storage_dir / "bergues.pdf").write_bytes(files.PDF)

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/events",
        json={"event_ids": [str(parade.id), str(rehearsal.id), str(ball.id)]},
    )

    assert response.status_code == 204
    assert await _group_ids(async_session, fanfare.id) == {group.id}
    assert not (private_storage_dir / "bergues.pdf").exists()


async def test_adding_an_unknown_event_is_refused(
    api_client, async_session, fake_redis
):
    """An event of another band, or none, is not found."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/events",
        json={"event_ids": [str(uuid7())]},
    )

    assert response.status_code == 404


async def test_take_events_out_of_a_group(api_client, async_session, fake_redis):
    """Taking an event out keeps it; taking the last one out deletes the
    group; an event outside the group is not found."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)
    concert = await _event(async_session, fanfare.id, "Concert", 4, group)
    outside = await _event(async_session, fanfare.id, "Rehearsal", 5)
    url = f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/events"

    first = await api_client.delete(f"{url}/{concert.id}")
    stranger = await api_client.delete(f"{url}/{outside.id}")
    last = await api_client.delete(f"{url}/{parade.id}")

    assert first.status_code == 204
    assert stranger.status_code == 404
    assert last.status_code == 204
    assert await _group_ids(async_session, fanfare.id) == set()


async def test_a_musician_takes_no_event_out(api_client, async_session, fake_redis):
    """Neither the board nor an organizer of the group: refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id)
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)

    response = await api_client.delete(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/events/{parade.id}"
    )

    assert response.status_code == 403


async def test_the_events_to_add(api_client, async_session, fake_redis):
    """Those to come and not in the group, the closest first, then those over,
    the latest first. An event of another group says so."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id, "Carnival")
    await _event(async_session, fanfare.id, "Parade", 3, group)
    other = await _group(async_session, fanfare.id, "Bergues")
    await _event(async_session, fanfare.id, "Masked ball", 5, other)
    await _event(async_session, fanfare.id, "Rehearsal", 4)
    await _event(async_session, fanfare.id, "Old ball", -30)
    await _event(async_session, fanfare.id, "Older ball", -60)

    offered = (
        await api_client.get(
            f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/candidates"
        )
    ).json()

    assert [event["name"] for event in offered] == [
        "Rehearsal",
        "Masked ball",
        "Old ball",
        "Older ball",
    ]
    assert offered[1]["group"] == {"id": str(other.id), "name": "Bergues"}


async def test_an_organizer_is_offered_the_events_they_organize(
    api_client, async_session, fake_redis
):
    """The events to add, for an organizer of the group: theirs only, out of
    any group or in a group they organize too."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)
    theirs = await _event(async_session, fanfare.id, "Concert", 4)
    await _event(async_session, fanfare.id, "Rehearsal", 5)
    await _organize_group(async_session, group, musician)
    await _organize_event(async_session, theirs, musician)
    their_group = await _group(async_session, fanfare.id, "Tour")
    await _organize_group(async_session, their_group, musician)
    on_tour = await _event(async_session, fanfare.id, "Tour date", 6, their_group)
    await _organize_event(async_session, on_tour, musician)
    other_group = await _group(async_session, fanfare.id, "Fair")
    at_fair = await _event(async_session, fanfare.id, "Fair date", 7, other_group)
    await _organize_event(async_session, at_fair, musician)

    offered = (
        await api_client.get(
            f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/candidates"
        )
    ).json()

    assert [event["name"] for event in offered] == ["Concert", "Tour date"]


async def test_the_files_of_a_group(
    api_client, async_session, fake_redis, private_storage_dir
):
    """Files are added, listed in order, reordered and deleted, within the
    limits of an event's."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)
    url = f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/attachments"

    added = await api_client.post(
        url,
        files=[
            ("files", ("road-book.pdf", BytesIO(files.PDF), "application/pdf")),
            ("files", ("map.png", BytesIO(files.PNG), "image/png")),
        ],
    )
    ids = [a["id"] for a in added.json()["attachments"]]
    reordered = await api_client.patch(url, json={"attachment_ids": ids[::-1]})
    wrong = await api_client.patch(url, json={"attachment_ids": ids[:1]})
    detail = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}")
    ).json()
    deleted = await api_client.delete(f"{url}/{ids[0]}")
    missing = await api_client.delete(f"{url}/{ids[0]}")

    assert added.status_code == 201
    assert [a["original_name"] for a in added.json()["attachments"]] == [
        "road-book.pdf",
        "map.png",
    ]
    assert reordered.status_code == 204
    assert wrong.status_code == 400
    assert [a["original_name"] for a in detail["attachments"]] == [
        "map.png",
        "road-book.pdf",
    ]
    assert deleted.status_code == 204
    assert missing.status_code == 404
    assert len(list(private_storage_dir.iterdir())) == 1


async def test_a_group_holds_ten_files_at_most(api_client, async_session, fake_redis):
    """As many as an event."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/attachments",
        files=[
            ("files", (f"{index}.pdf", BytesIO(files.PDF), "application/pdf"))
            for index in range(11)
        ],
    )

    assert response.status_code == 400
    assert response.json()["code"] == "too_many_attachments"


async def test_deleting_a_group_deletes_its_files(
    api_client, async_session, fake_redis, private_storage_dir
):
    """Its events stay; its files go."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)
    url = f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}"
    await api_client.post(
        f"{url}/attachments",
        files=[("files", ("road-book.pdf", BytesIO(files.PDF), "application/pdf"))],
    )

    response = await api_client.delete(url)

    assert response.status_code == 204
    assert list(private_storage_dir.iterdir()) == []


async def test_an_event_leaving_its_group_deletes_the_group_files(
    api_client, async_session, fake_redis, private_storage_dir
):
    """The event form takes the last event out: the group's files go."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id)
    parade = await _event(async_session, fanfare.id, "Parade", 3, group)
    await api_client.post(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/attachments",
        files=[("files", ("road-book.pdf", BytesIO(files.PDF), "application/pdf"))],
    )

    await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/events/{parade.id}", json={"group_id": None}
    )

    assert list(private_storage_dir.iterdir()) == []


async def test_the_export_holds_the_notes_organizers_and_files(async_session):
    """The export carries what a group holds."""
    fanfare = FanfareFactory()
    user = UserFactory()
    async_session.add_all([fanfare, user])
    await async_session.commit()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add(musician)
    group = await _group(async_session, fanfare.id, "Dunkirk carnival")
    group.notes = "Bus at 7 am"
    await _event(async_session, fanfare.id, "Parade", 3, group)
    await _organize_group(async_session, group, musician)
    async_session.add(
        EventGroupAttachment(
            group_id=group.id,
            filename="road.pdf",
            original_name="Road book.pdf",
            content_type="application/pdf",
        )
    )
    await async_session.commit()

    data, _files = await band_data(async_session, fanfare, datetime.now(UTC))

    [exported] = data["event_groups"]
    assert exported["notes"] == "Bus at 7 am"
    assert exported["organizer_ids"] == [str(musician.id)]
    assert [a["name"] for a in exported["attachments"]] == ["Road book.pdf"]


async def test_an_organizer_set_aside_as_a_guest_edits_no_more(
    api_client, async_session, fake_redis
):
    """Being a guest sets a musician aside: the organizer row stays, the right
    goes, as for an event."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    group = await _group(async_session, fanfare.id)
    await _event(async_session, fanfare.id, "Parade", 3, group)
    await _organize_group(async_session, group, musician)
    musician.role = MusicianRole.GUEST
    await async_session.commit()

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}", json={"notes": "Mine"}
    )

    assert response.status_code == 403


async def test_the_attendance_table_names_the_groups_and_keeps_them_whole(
    api_client, async_session, fake_redis
):
    """Each column says its group, and a page holds every event of the groups
    it reaches."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    tour = await _group(async_session, fanfare.id, "Tour")
    await _event(async_session, fanfare.id, "Rennes", 1, tour)
    await _event(async_session, fanfare.id, "Rehearsal", 2)
    await _event(async_session, fanfare.id, "Brest", 3, tour)
    await _event(async_session, fanfare.id, "Later", 4)

    page = (
        await api_client.get(
            f"/api/fanfare/{fanfare.slug}/attendance-matrix", params={"limit": 1}
        )
    ).json()

    assert [event["name"] for event in page["events"]] == [
        "Rennes",
        "Rehearsal",
        "Brest",
    ]
    assert page["events"][0]["group"] == {"id": str(tour.id), "name": "Tour"}
    assert page["events"][1]["group"] is None
    assert page["next_cursor"] is not None


# --- Out of its group, an event is named after it ---


async def test_the_push_for_a_new_event_names_its_group(
    api_client, async_session, fake_redis, held_at_once
):
    """A push says "Dunkirk carnival · Parade": "Parade" alone says little."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id, "Dunkirk carnival")
    await _event(async_session, fanfare.id, "Concert", 3, group)
    start = datetime.now(UTC) + timedelta(days=3)

    with patch(
        "fanfaron.services.held_notifications.notify_event_created",
        new_callable=AsyncMock,
    ) as notify:
        response = await api_client.post(
            f"/api/fanfare/{fanfare.slug}/events",
            json={
                "name": "Parade",
                "start_date": start.isoformat(),
                "group_id": str(group.id),
            },
        )

    assert response.status_code == 201
    mention = notify.call_args.args[3]
    assert mention.label.render("en") == "Dunkirk carnival · Parade"


async def test_a_clash_names_the_other_event_after_its_group(
    api_client, async_session, fake_redis
):
    """The clash with another band's event names that event's group, on the
    event's page and in the list of all my bands."""
    fanfare, user, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    async_session.add(MusicianFactory(user_id=user.id, fanfare_id=other.id))
    await async_session.commit()
    tour = await _group(async_session, other.id, "Brittany tour")
    await _event(async_session, other.id, "Rennes", 3, tour)
    gig = await _event(async_session, fanfare.id, "Gig", 3)

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/events/{gig.id}")

    [conflict] = response.json()["event"]["conflicts"]
    assert conflict["event_name"] == "Rennes"
    assert conflict["event_group_name"] == "Brittany tour"

    mine = (await api_client.get("/api/auth/events")).json()["items"]
    [listed] = [item for item in mine if item["id"] == str(gig.id)]
    assert listed["conflicts"][0]["event_group_name"] == "Brittany tour"


async def test_a_claim_names_its_event_after_its_group(
    api_client, async_session, fake_redis
):
    """A claim and the claims summed per event name the event's group."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    group = await _group(async_session, fanfare.id, "Dunkirk carnival")
    parade = await _event(async_session, fanfare.id, "Parade", -3, group)
    async_session.add(
        ExpenseFactory(
            fanfare_id=fanfare.id, event_id=parade.id, musician_id=musician.id
        )
    )
    await async_session.commit()

    claims = await api_client.get(f"/api/fanfare/{fanfare.slug}/expenses")
    by_event = await api_client.get(f"/api/fanfare/{fanfare.slug}/expenses/by-event")

    assert claims.json()["items"][0]["event_group_name"] == "Dunkirk carnival"
    assert by_event.json()["items"][0]["event_group_name"] == "Dunkirk carnival"
