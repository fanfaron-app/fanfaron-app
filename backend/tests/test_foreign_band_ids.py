"""A board member of one band cannot reach another band's rows by their ids.

The caller sits on the board of band A, and every request uses A's slug. A
route with one id gets the id of B's row. A route with two ids gets A's parent
and B's child, so the child must be looked up inside its parent. Every route
must answer 404, and the table must list every route that takes an id.
"""

import re
from types import SimpleNamespace

import pytest

from fanfaron.models import (
    Announcement,
    EventAttachment,
    EventGroup,
    EventGroupAttachment,
    EventSetlist,
    ExpenseCategory,
    Instrument,
    Invoice,
    InvoiceKind,
    Setlist,
    SetlistItem,
)
from tests.factories import (
    EventFactory,
    ExpenseFactory,
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    PieceFactory,
    UserFactory,
)
from tests.helpers import setup_member
from tests.routes import api_routes

PDF = [("files", ("road-book.pdf", b"%PDF-1.4", "application/pdf"))]

# For each route: its path parameters, as attributes of A's rows (`a`) or B's
# rows (`b`), and what it sends: `json`, `data` (a form) or `files`.
ROUTES = {
    ("GET", "/billing/invoices/{invoice_id}/pdf"): ("b.invoice", {}),
    ("GET", "/events/{event_id}"): ("b.event", {}),
    ("PATCH", "/events/{event_id}"): ("b.event", {"json": {"name": "Gig"}}),
    ("DELETE", "/events/{event_id}"): ("b.event", {}),
    ("POST", "/events/{event_id}/restore"): ("b.event", {}),
    ("POST", "/events/{event_id}/publish"): ("b.event", {}),
    ("GET", "/events/{event_id}/export.ics"): ("b.event", {}),
    ("POST", "/events/{event_id}/attachments"): ("b.event", {"files": PDF}),
    ("PATCH", "/events/{event_id}/attachments"): (
        "b.event",
        {"json": {"attachment_ids": []}},
    ),
    ("DELETE", "/events/{event_id}/attachments/{attachment_id}"): (
        "a.event b.event_attachment",
        {},
    ),
    ("PUT", "/events/{event_id}/attendance"): (
        "b.event",
        {"json": {"status": "PRESENT"}},
    ),
    ("PUT", "/events/{event_id}/attendance/{musician_id}"): (
        "a.event b.musician",
        {"json": {"status": "PRESENT"}},
    ),
    ("POST", "/events/{event_id}/setlists"): (
        "a.event",
        {"json": {"setlist_id": "b.setlist"}},
    ),
    ("PATCH", "/events/{event_id}/setlists"): (
        "b.event",
        {"json": {"setlist_ids": []}},
    ),
    ("DELETE", "/events/{event_id}/setlists/{setlist_id}"): ("a.event b.setlist", {}),
    ("GET", "/event-groups/{group_id}"): ("b.group", {}),
    ("PATCH", "/event-groups/{group_id}"): ("b.group", {"json": {"name": "Tour"}}),
    ("DELETE", "/event-groups/{group_id}"): ("b.group", {}),
    ("GET", "/event-groups/{group_id}/candidates"): ("b.group", {}),
    ("POST", "/event-groups/{group_id}/events"): (
        "a.group",
        {"json": {"event_ids": ["b.event"]}},
    ),
    ("DELETE", "/event-groups/{group_id}/events/{event_id}"): (
        "a.group b.grouped_event",
        {},
    ),
    ("POST", "/event-groups/{group_id}/attachments"): ("b.group", {"files": PDF}),
    ("PATCH", "/event-groups/{group_id}/attachments"): (
        "b.group",
        {"json": {"attachment_ids": []}},
    ),
    ("DELETE", "/event-groups/{group_id}/attachments/{attachment_id}"): (
        "a.group b.group_attachment",
        {},
    ),
    ("PUT", "/instruments/{instrument_id}"): ("b.instrument", {"json": {}}),
    ("DELETE", "/instruments/{instrument_id}"): ("b.instrument", {}),
    ("PATCH", "/musicians/{musician_id}"): ("b.musician", {"json": {}}),
    ("DELETE", "/musicians/{musician_id}"): ("b.musician", {}),
    ("PATCH", "/invitations/{invitation_id}"): (
        "b.invitation",
        {"json": {"role": "BOARD"}},
    ),
    ("DELETE", "/invitations/{musician_id}"): ("b.invitation", {}),
    ("GET", "/announcements/{announcement_id}"): ("b.announcement", {}),
    ("PATCH", "/announcements/{announcement_id}"): (
        "b.announcement",
        {"data": {"content": "Hello"}},
    ),
    ("DELETE", "/announcements/{announcement_id}"): ("b.announcement", {}),
    ("PATCH", "/expense-categories/{category_id}"): (
        "b.category",
        {"json": {"name": "Fuel", "rate": 50}},
    ),
    ("DELETE", "/expense-categories/{category_id}"): ("b.category", {}),
    ("GET", "/expenses/{expense_id}"): ("b.expense", {}),
    ("PATCH", "/expenses/{expense_id}"): (
        "b.expense",
        {"data": {"amount": "1000", "spent_on": "2027-03-01"}},
    ),
    ("DELETE", "/expenses/{expense_id}"): ("b.expense", {}),
    ("GET", "/pieces/{piece_id}"): ("b.piece", {}),
    ("PATCH", "/pieces/{piece_id}"): ("b.piece", {"data": {"title": "Tune"}}),
    ("DELETE", "/pieces/{piece_id}"): ("b.piece", {}),
    ("GET", "/setlists/{setlist_id}"): ("b.setlist", {}),
    ("PATCH", "/setlists/{setlist_id}"): ("b.setlist", {"json": {"name": "Set"}}),
    ("DELETE", "/setlists/{setlist_id}"): ("b.setlist", {}),
    ("POST", "/setlists/{setlist_id}/duplicate"): (
        "b.setlist",
        {"json": {"name": "Set"}},
    ),
    ("POST", "/setlists/{setlist_id}/items"): (
        "a.setlist",
        {"json": {"piece_id": "b.piece"}},
    ),
    ("PATCH", "/setlists/{setlist_id}/items"): (
        "b.setlist",
        {"json": {"item_ids": []}},
    ),
    ("DELETE", "/setlists/{setlist_id}/items/{item_id}"): ("a.setlist b.item", {}),
}


async def _band_rows(session, fanfare) -> SimpleNamespace:
    """One row of each resource a route reaches by id, in this band."""
    member_user, invited_user = UserFactory(), UserFactory()
    event = EventFactory(fanfare_id=fanfare.id)
    group = EventGroup(fanfare_id=fanfare.id, name="Carnival")
    piece = PieceFactory(fanfare_id=fanfare.id)
    setlist = Setlist(fanfare_id=fanfare.id, name="Set")
    session.add_all([member_user, invited_user, event, group, piece, setlist])
    await session.commit()

    musician = MusicianFactory(user_id=member_user.id, fanfare_id=fanfare.id)
    grouped_event = EventFactory(fanfare_id=fanfare.id, group_id=group.id)
    attachment = {"filename": "f.pdf", "original_name": "f.pdf", "content_type": "x"}
    rows = SimpleNamespace(
        event=event,
        group=group,
        piece=piece,
        setlist=setlist,
        musician=musician,
        grouped_event=grouped_event,
        event_attachment=EventAttachment(event_id=event.id, **attachment),
        group_attachment=EventGroupAttachment(group_id=group.id, **attachment),
        instrument=Instrument(fanfare_id=fanfare.id, kind="tuba"),
        invitation=InvitationFactory(fanfare_id=fanfare.id, user_id=invited_user.id),
        category=ExpenseCategory(fanfare_id=fanfare.id, name="Fuel"),
        item=SetlistItem(setlist_id=setlist.id, piece_id=piece.id),
        invoice=Invoice(
            kind=InvoiceKind.INVOICE,
            fanfare_id=fanfare.id,
            band_name=fanfare.name,
            amount_cents=1000,
            number=f"I-{fanfare.id.hex[:8]}",
        ),
    )
    session.add_all(
        [
            musician,
            grouped_event,
            rows.event_attachment,
            rows.group_attachment,
            rows.instrument,
            rows.invitation,
            rows.category,
            rows.item,
            rows.invoice,
            EventSetlist(event_id=event.id, setlist_id=setlist.id),
        ]
    )
    await session.commit()

    rows.announcement = Announcement(
        fanfare_id=fanfare.id, author_id=musician.id, content="Hi"
    )
    rows.expense = ExpenseFactory(fanfare_id=fanfare.id, musician_id=musician.id)
    session.add_all([rows.announcement, rows.expense])
    await session.commit()
    return rows


def _resolve(value, bands: dict[str, SimpleNamespace]):
    """Replace each `a.row` or `b.row` in a body with that row's id."""
    if isinstance(value, dict):
        return {key: _resolve(item, bands) for key, item in value.items()}

    if isinstance(value, list):
        return [_resolve(item, bands) for item in value]

    if isinstance(value, str) and re.fullmatch(r"[ab]\.\w+", value):
        band, row = value.split(".")
        return str(getattr(bands[band], row).id)

    return value


def test_the_table_lists_every_route_with_an_id():
    """A new band route with an id fails here until it joins the table."""
    with_ids = {
        (route.method, route.path.removeprefix("/fanfare/{slug}"))
        for route in api_routes()
        if route.path.startswith("/fanfare/{slug}/")
        and re.search(r"\{(?!slug\})[^}]+\}", route.path)
    }

    assert with_ids == ROUTES.keys()


@pytest.mark.parametrize(
    ("method", "path"), list(ROUTES), ids=[f"{m} {p}" for m, p in ROUTES]
)
async def test_another_bands_row_is_not_found(
    api_client, async_session, fake_redis, method, path
):
    """The id of another band's row answers 404, as an unknown id would."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()

    bands = {
        "a": await _band_rows(async_session, fanfare),
        "b": await _band_rows(async_session, other),
    }
    ids, request = ROUTES[method, path]
    names = re.findall(r"\{(\w+)\}", path)
    values = [_resolve(value, bands) for value in ids.split()]
    url = f"/api/fanfare/{fanfare.slug}{path.format(**dict(zip(names, values, strict=True)))}"

    response = await api_client.request(method, url, **_resolve(request, bands))

    assert response.status_code == 404, response.text
    assert response.json()["code"] == "not_found"
