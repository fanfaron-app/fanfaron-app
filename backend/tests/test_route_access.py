"""Who may call each API route, checked on the route table.

A new route fails these tests until someone decides who may call it: open to
anyone, to the band's members, or to its board.
"""

import re
from uuid import uuid4

import pytest

from fanfaron.main import app
from fanfaron.routers.dependencies import (
    _board_musician,
    fanfare_member,
    get_redis,
    require_board,
)
from tests.routes import api_routes

# Routes that answer without a session.
PUBLIC = {
    ("POST", "/auth/login"),
    ("POST", "/auth/login/verify"),
    ("POST", "/auth/logout"),
    ("POST", "/billing/webhook"),
    ("GET", "/billing/prices"),
    ("GET", "/calendar/fanfare/{token}.ics"),
    ("GET", "/calendar/fanfare/{token}/confirmed.ics"),
    ("GET", "/calendar/public/{token}.ics"),
    ("GET", "/calendar/user/{token}.ics"),
    ("GET", "/calendar/user/{token}/confirmed.ics"),
    ("POST", "/client-errors"),
    ("GET", "/config"),
    ("GET", "/health"),
    ("GET", "/health/ready"),
    ("GET", "/invitations/link/{token}"),
    ("GET", "/link-preview/{path:path}"),
}

# Band routes for a person who is invited, so not a member yet. Each one looks
# up the caller's own pending invitation.
FOR_INVITEES = {
    ("GET", "/fanfare/{slug}/invitation"),
    ("POST", "/fanfare/{slug}/invitations/accept"),
    ("POST", "/fanfare/{slug}/invitations/decline"),
}

EVENT_EDITORS = "the board or the event's organizers, checked in the handler"
GROUP_EDITORS = "the board or the group's organizers, checked in the handler"
BOARD_IN_HANDLER = "the board, checked in the handler"

# Band routes that change something without the board dependency, and who may
# call them.
MEMBER_WRITABLE = {
    ("POST", "/fanfare/{slug}/announcements/mark-read"): "a member, for themselves",
    ("POST", "/fanfare/{slug}/calendar/regenerate"): "a member, their own feed",
    ("PATCH", "/fanfare/{slug}/event-groups/{group_id}"): GROUP_EDITORS,
    ("DELETE", "/fanfare/{slug}/event-groups/{group_id}"): GROUP_EDITORS,
    ("POST", "/fanfare/{slug}/event-groups/{group_id}/attachments"): GROUP_EDITORS,
    ("PATCH", "/fanfare/{slug}/event-groups/{group_id}/attachments"): GROUP_EDITORS,
    (
        "DELETE",
        "/fanfare/{slug}/event-groups/{group_id}/attachments/{attachment_id}",
    ): GROUP_EDITORS,
    ("POST", "/fanfare/{slug}/event-groups/{group_id}/events"): GROUP_EDITORS,
    (
        "DELETE",
        "/fanfare/{slug}/event-groups/{group_id}/events/{event_id}",
    ): GROUP_EDITORS,
    ("PATCH", "/fanfare/{slug}/events/{event_id}"): EVENT_EDITORS,
    ("POST", "/fanfare/{slug}/events/{event_id}/attachments"): EVENT_EDITORS,
    ("PATCH", "/fanfare/{slug}/events/{event_id}/attachments"): EVENT_EDITORS,
    (
        "DELETE",
        "/fanfare/{slug}/events/{event_id}/attachments/{attachment_id}",
    ): EVENT_EDITORS,
    ("PUT", "/fanfare/{slug}/events/{event_id}/attendance"): "a member, their answer",
    (
        "PUT",
        "/fanfare/{slug}/events/{event_id}/attendance/{musician_id}",
    ): BOARD_IN_HANDLER,
    ("POST", "/fanfare/{slug}/events/{event_id}/setlists"): EVENT_EDITORS,
    ("PATCH", "/fanfare/{slug}/events/{event_id}/setlists"): EVENT_EDITORS,
    (
        "DELETE",
        "/fanfare/{slug}/events/{event_id}/setlists/{setlist_id}",
    ): EVENT_EDITORS,
    ("POST", "/fanfare/{slug}/expenses"): "a member, their claim; the board, anyone's",
    (
        "PATCH",
        "/fanfare/{slug}/expenses/{expense_id}",
    ): "its musician while pending; the board, any",
    (
        "DELETE",
        "/fanfare/{slug}/expenses/{expense_id}",
    ): "its musician while pending; the board, any",
    ("POST", "/fanfare/{slug}/invitations/accept"): "the invitee",
    ("POST", "/fanfare/{slug}/invitations/decline"): "the invitee",
    ("POST", "/fanfare/{slug}/leave"): "a member, themselves",
    ("PATCH", "/fanfare/{slug}/musicians/me"): "a member, their own profile",
    ("PATCH", "/fanfare/{slug}/notification-preferences"): "a member, their own",
    ("POST", "/fanfare/{slug}/pieces"): "any member adds a piece",
    ("PATCH", "/fanfare/{slug}/pieces/{piece_id}"): "the board or its arrangers",
    ("DELETE", "/fanfare/{slug}/pieces/{piece_id}"): "the board or its arrangers",
    ("POST", "/fanfare/{slug}/setlists"): BOARD_IN_HANDLER,
    ("PATCH", "/fanfare/{slug}/setlists/{setlist_id}"): BOARD_IN_HANDLER,
    ("DELETE", "/fanfare/{slug}/setlists/{setlist_id}"): BOARD_IN_HANDLER,
    ("POST", "/fanfare/{slug}/setlists/{setlist_id}/duplicate"): BOARD_IN_HANDLER,
    ("POST", "/fanfare/{slug}/setlists/{setlist_id}/items"): BOARD_IN_HANDLER,
    ("PATCH", "/fanfare/{slug}/setlists/{setlist_id}/items"): BOARD_IN_HANDLER,
    (
        "DELETE",
        "/fanfare/{slug}/setlists/{setlist_id}/items/{item_id}",
    ): BOARD_IN_HANDLER,
}

ROUTES = api_routes()


def _band_routes():
    """The routes under a band's slug."""
    return [route for route in ROUTES if "{slug}" in route.path]


@pytest.fixture
def anonymous(client, fake_redis, monkeypatch):
    """A client with no session. It reaches no database: a route that reads one
    before it checks the session fails here."""
    monkeypatch.setitem(app.dependency_overrides, get_redis, lambda: fake_redis)
    return client


@pytest.mark.parametrize(
    ("method", "path"),
    [
        (route.method, route.path)
        for route in ROUTES
        if (route.method, route.path) not in PUBLIC
    ],
    ids=lambda value: value,
)
async def test_a_route_needs_a_session(anonymous, method, path):
    """Every route that is not public refuses a caller with no session."""
    url = "/api" + re.sub(r"\{[^}]+\}", str(uuid4()), path)

    response = await anonymous.request(method, url)

    assert response.status_code == 401


def test_the_lists_hold_only_existing_routes():
    """Each route listed here exists, so the lists cannot hide a removed one."""
    paths = {(route.method, route.path) for route in ROUTES}

    assert paths >= PUBLIC | FOR_INVITEES | MEMBER_WRITABLE.keys()


def test_a_band_route_checks_membership():
    """Every route under a band's slug checks that the caller is a member,
    except the invitee's own routes."""
    unchecked = {
        (route.method, route.path)
        for route in _band_routes()
        if fanfare_member not in route.dependencies
    }

    assert unchecked == FOR_INVITEES


def test_a_band_write_is_for_the_board_or_listed():
    """A band route that changes something depends on the board, or is listed
    with who may call it."""
    open_writes = {
        (route.method, route.path)
        for route in _band_routes()
        if route.method != "GET"
        and not {require_board, _board_musician} & route.dependencies
    }

    assert open_writes == MEMBER_WRITABLE.keys()
