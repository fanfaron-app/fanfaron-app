"""Refusals that no route-specific test covered: role checks and disabled
sections."""

from uuid import uuid7

import pytest

from fanfaron.errors import ErrorCode
from fanfaron.models import EventGroup
from tests.factories import EventFactory
from tests.helpers import setup_member


def _refused(response, status: int, code: ErrorCode) -> None:
    """Check that the API refused with this status and error code."""
    assert response.status_code == status, response.text
    assert response.json()["code"] == code


async def _plain_member_with_group(session, fake_redis, client):
    """A plain member of a band that has a group of events, and the group."""
    fanfare, _, _ = await setup_member(session, fake_redis, client, is_board=False)
    group = EventGroup(fanfare_id=fanfare.id, name="Carnival")
    session.add(group)
    await session.commit()

    session.add(EventFactory(fanfare_id=fanfare.id, group_id=group.id))
    await session.commit()
    return fanfare, group


async def test_a_member_cannot_delete_a_setlist(api_client, async_session, fake_redis):
    """Deleting a setlist is for the board."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.delete(
        f"/api/fanfare/{fanfare.slug}/setlists/{uuid7()}"
    )

    _refused(response, 403, ErrorCode.FORBIDDEN)


async def test_a_member_cannot_list_the_events_to_add_to_a_group(
    api_client, async_session, fake_redis
):
    """Only those who edit a group see the events they could add to it."""
    fanfare, group = await _plain_member_with_group(
        async_session, fake_redis, api_client
    )

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/candidates"
    )

    _refused(response, 403, ErrorCode.FORBIDDEN)


async def test_a_member_cannot_add_files_to_a_group(
    api_client, async_session, fake_redis
):
    """Only those who edit a group add files to it."""
    fanfare, group = await _plain_member_with_group(
        async_session, fake_redis, api_client
    )

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/attachments",
        files=[("files", ("road-book.pdf", b"%PDF-1.4", "application/pdf"))],
    )

    _refused(response, 403, ErrorCode.FORBIDDEN)


async def test_a_member_cannot_delete_a_file_of_a_group(
    api_client, async_session, fake_redis
):
    """Only those who edit a group delete its files."""
    fanfare, group = await _plain_member_with_group(
        async_session, fake_redis, api_client
    )

    response = await api_client.delete(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/attachments/{uuid7()}"
    )

    _refused(response, 403, ErrorCode.FORBIDDEN)


async def test_a_member_cannot_reorder_the_files_of_a_group(
    api_client, async_session, fake_redis
):
    """Only those who edit a group reorder its files."""
    fanfare, group = await _plain_member_with_group(
        async_session, fake_redis, api_client
    )

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/event-groups/{group.id}/attachments",
        json={"attachment_ids": []},
    )

    _refused(response, 403, ErrorCode.FORBIDDEN)


@pytest.mark.parametrize(
    ("method", "path", "body"),
    [
        ("PATCH", "invitations/{id}", {"role": "board"}),
        ("PATCH", "expense-categories/{id}", {"name": "Fuel", "rate": 50}),
        ("DELETE", "expense-categories/{id}", None),
    ],
)
async def test_a_member_cannot_use_a_board_route(
    api_client, async_session, fake_redis, method, path, body
):
    """Changing an invitation or an expense category is for the board."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    url = f"/api/fanfare/{fanfare.slug}/{path.format(id=uuid7())}"

    response = await api_client.request(method, url, json=body)

    _refused(response, 403, ErrorCode.FORBIDDEN)


@pytest.mark.parametrize(
    ("switched_off", "path"),
    [
        ("events_enabled", "event-groups"),
        ("expenses_enabled", "expenses"),
        ("expenses_enabled", "expense-categories"),
        ("partitions_enabled", "pieces"),
        ("setlists_enabled", "setlists"),
        # Setlists are made of sheet music: they go when it goes.
        ("partitions_enabled", "setlists"),
    ],
)
async def test_a_disabled_section_is_refused(
    api_client, async_session, fake_redis, switched_off, path
):
    """A section the band switched off answers no request."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    setattr(fanfare, switched_off, False)
    async_session.add(fanfare)

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/{path}")

    _refused(response, 403, ErrorCode.SECTION_DISABLED)
