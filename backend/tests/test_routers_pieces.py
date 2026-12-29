import json
import time
from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, patch
from uuid import uuid4

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import select

from fanfaron.config import settings
from fanfaron.models import (
    HeldTopic,
    Instrument,
    MusicianRole,
    PendingNotification,
    Piece,
    PieceAttachment,
)
from fanfaron.routers import piece_schemas, pieces
from fanfaron.services import held_notifications, storage
from fanfaron.services import pieces as piece_service
from fanfaron.services.attachments import PIECE_FILES
from fanfaron.services.notification_kinds import PIECE_CREATED
from tests import files
from tests.factories import (
    FanfareFactory,
    InstrumentFactory,
    InvitationFactory,
    MusicianFactory,
    PartFactory,
    PieceArrangerFactory,
    PieceFactory,
    UserFactory,
)
from tests.helpers import assert_refused, setup_member

_KIND_BY_LABEL = {
    "Trumpet": "TRUMPET",
    "Tuba": "TUBA",
    "Alto Sax": "SAX_ALTO",
    "Tenor Sax": "SAX_TENOR",
}


async def _add_instrument(session: AsyncSession, fanfare_id, name: str):
    instrument = InstrumentFactory(fanfare_id=fanfare_id, kind=_KIND_BY_LABEL[name])
    session.add(instrument)
    await session.commit()
    return instrument


async def _seed_piece(
    session, fanfare_id, title, parts, *, arrangers=None, is_active=True
):
    """Persist a piece with parts. `parts` is a list of (label, [instruments])."""
    piece = PieceFactory(
        fanfare_id=fanfare_id,
        title=title,
        arrangers=arrangers or [],
        is_active=is_active,
    )
    session.add(piece)
    await session.flush()
    for label, instruments in parts:
        session.add(
            PartFactory(piece_id=piece.id, label=label, instruments=list(instruments))
        )

    await session.commit()
    return piece


def _pdf(name: str, size: int = 32):
    """A real PDF, padded when a test cares about its length."""
    content = files.PDF + b"0" * size
    return ("files", (name, BytesIO(content), "application/pdf"))


def _meta(*instrument_id_lists, labels=None):
    labels = labels or [None] * len(instrument_id_lists)
    return json.dumps(
        [
            {"instrument_ids": [str(i) for i in ids], "label": label}
            for ids, label in zip(instrument_id_lists, labels, strict=True)
        ]
    )


# --- List ---


async def test_list_pieces_empty(api_client, async_session, fake_redis):
    """A band with no piece gives an empty list."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces")
    assert response.status_code == 200
    assert response.json() == {"items": [], "next_cursor": None}


async def test_list_pieces_sorted_alphabetically(api_client, async_session, fake_redis):
    """Pieces are listed by title, in alphabetical order."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    await _seed_piece(async_session, fanfare.id, "Zombie", [(None, [trumpet])])
    await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    await _seed_piece(async_session, fanfare.id, "Malaguena", [(None, [trumpet])])

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces")
    titles = [p["title"] for p in response.json()["items"]]
    assert titles == ["Caravan", "Malaguena", "Zombie"]


async def test_list_pieces_search(api_client, async_session, fake_redis):
    """A search keeps only the pieces whose title matches."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    await _seed_piece(async_session, fanfare.id, "Zombie", [(None, [trumpet])])

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces", params={"search": "car"}
    )
    titles = [p["title"] for p in response.json()["items"]]
    assert titles == ["Caravan"]


async def test_list_pieces_search_ignores_accents(
    api_client, async_session, fake_redis
):
    """Typing a title without its accents still finds it."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    await _seed_piece(async_session, fanfare.id, "Été indien", [(None, [trumpet])])

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces", params={"search": "ete"}
    )
    titles = [p["title"] for p in response.json()["items"]]
    assert titles == ["Été indien"]


@pytest.mark.parametrize(
    ("search", "titles"),
    [("100%", ["100% Funk"]), ("a_b", ["a_b"]), ("\\", ["Back\\slash"])],
)
async def test_list_pieces_search_takes_wildcards_literally(
    api_client, async_session, fake_redis, search, titles
):
    """`%`, `_` and `\\` in a search stand for themselves."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    for title in ("100% Funk", "1000 years", "a_b", "axb", "Back\\slash"):
        await _seed_piece(async_session, fanfare.id, title, [(None, [trumpet])])

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces", params={"search": search}
    )
    assert [p["title"] for p in response.json()["items"]] == titles


@pytest.mark.parametrize(
    ("active", "titles"),
    [(None, ["Caravan", "Zombie"]), ("true", ["Caravan"]), ("false", ["Zombie"])],
)
async def test_list_pieces_by_state(
    api_client, async_session, fake_redis, active, titles
):
    """The list keeps the pieces the band plays apart from the others on demand."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    await _seed_piece(
        async_session, fanfare.id, "Zombie", [(None, [trumpet])], is_active=False
    )

    params = {"active": active} if active else {}
    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces", params=params
    )
    items = response.json()["items"]
    assert [p["title"] for p in items] == titles
    assert all(p["is_active"] == (p["title"] == "Caravan") for p in items)


async def test_list_pieces_pagination(api_client, async_session, fake_redis):
    """Pieces come in pages, with a cursor to the next one."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    for title in ["Alpha", "Bravo", "Charlie"]:
        await _seed_piece(async_session, fanfare.id, title, [(None, [trumpet])])

    first = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces", params={"limit": 2}
    )
    data = first.json()
    assert [p["title"] for p in data["items"]] == ["Alpha", "Bravo"]
    assert data["next_cursor"] is not None

    second = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces",
        params={"limit": 2, "cursor": data["next_cursor"]},
    )
    data2 = second.json()
    assert [p["title"] for p in data2["items"]] == ["Charlie"]
    assert data2["next_cursor"] is None


async def test_list_pieces_invalid_cursor(api_client, async_session, fake_redis):
    """A malformed cursor is refused with a 400."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces", params={"cursor": "not-base64!!"}
    )
    assert response.status_code == 400


async def test_list_pieces_part_count(api_client, async_session, fake_redis):
    """Each listed piece gives its number of parts."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    tuba = await _add_instrument(async_session, fanfare.id, "Tuba")
    await _seed_piece(
        async_session, fanfare.id, "Caravan", [(None, [trumpet]), (None, [tuba])]
    )

    items = (await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces")).json()[
        "items"
    ]
    assert items[0]["part_count"] == 2


async def test_list_pieces_requires_membership(api_client, async_session, fake_redis):
    """A visitor who is not logged in cannot list the pieces."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces")
    assert response.status_code == 401


# --- Manifest ---


async def test_pieces_manifest(api_client, async_session, fake_redis):
    """The manifest lists each piece with its files, URLs and exact sizes."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    uploaded_bytes = len(files.PDF) + 32
    created = (
        await api_client.post(
            f"/api/fanfare/{fanfare.slug}/pieces",
            data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
            files=[_pdf("Caravan - Trumpet.pdf")],
        )
    ).json()

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/manifest")
    assert response.status_code == 200
    pieces = response.json()["pieces"]
    assert len(pieces) == 1
    assert pieces[0]["id"] == created["id"]
    listed = pieces[0]["files"]
    assert len(listed) == 1
    assert listed[0]["url"] == created["parts"][0]["filename"]
    assert pieces[0]["is_active"] is True
    assert pieces[0]["updated_at"] == created["updated_at"]
    # The exact length, not merely a positive one: the size is recorded at
    # upload now rather than measured on demand, and a column filled with any
    # constant whatsoever would satisfy `> 0`.
    assert listed[0]["size"] == uploaded_bytes


async def test_pieces_manifest_groups_by_piece(api_client, async_session, fake_redis):
    """The manifest groups the files under the piece they belong to."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    tuba = await _add_instrument(async_session, fanfare.id, "Tuba")
    await _seed_piece(
        async_session, fanfare.id, "Caravan", [(None, [trumpet]), (None, [tuba])]
    )
    await _seed_piece(async_session, fanfare.id, "Zombie", [(None, [trumpet])])

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/manifest")
    assert response.status_code == 200
    pieces = response.json()["pieces"]
    assert len(pieces) == 2
    assert sorted(len(p["files"]) for p in pieces) == [1, 2]


async def test_pieces_manifest_unrecorded_size(api_client, async_session, fake_redis):
    """A part uploaded before the column existed is listed, at size 0.

    Zero is what the manifest reported for such a part when it still asked the
    object store, so a row the backfill has not reached yet is listed exactly as
    it was — a file to download, of unknown length. It has to stay listed: the
    size only feeds the "N MB on this device" line, while dropping the entry
    would cost the musician the part.
    """
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/manifest")
    assert response.status_code == 200
    files = response.json()["pieces"][0]["files"]
    assert len(files) == 1
    assert files[0]["size"] == 0


async def test_pieces_manifest_filtered_by_instrument(
    api_client, async_session, fake_redis
):
    """The filter keeps one desk's parts, and still lists every piece."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    tuba = await _add_instrument(async_session, fanfare.id, "Tuba")
    caravan = await _seed_piece(
        async_session, fanfare.id, "Caravan", [(None, [trumpet]), (None, [tuba])]
    )
    zombie = await _seed_piece(async_session, fanfare.id, "Zombie", [(None, [tuba])])

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/manifest",
        params={"instruments": str(trumpet.id)},
    )
    assert response.status_code == 200
    files_by_piece = {p["id"]: p["files"] for p in response.json()["pieces"]}
    assert len(files_by_piece[str(caravan.id)]) == 1
    # A piece the desk does not play keeps its entry so its metadata is cached.
    assert files_by_piece[str(zombie.id)] == []


async def test_pieces_manifest_shared_part_listed_once(
    api_client, async_session, fake_redis
):
    """A part written for two instruments is not duplicated when both are asked."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    tuba = await _add_instrument(async_session, fanfare.id, "Tuba")
    await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet, tuba])])

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/manifest",
        params={"instruments": [str(trumpet.id), str(tuba.id)]},
    )
    assert response.status_code == 200
    files = response.json()["pieces"][0]["files"]
    assert len(files) == 1
    assert set(files[0]["instrument_ids"]) == {str(trumpet.id), str(tuba.id)}


async def test_pieces_manifest_requires_membership(
    api_client, async_session, fake_redis
):
    """A visitor who is not logged in cannot read the manifest."""
    fanfare = FanfareFactory()
    async_session.add(fanfare)
    await async_session.commit()

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/manifest")
    assert response.status_code == 401


# --- Manifest revalidation ---


async def _manifest_tag(api_client, slug, query=""):
    """The validator the manifest currently answers with."""
    response = await api_client.get(
        f"/api/fanfare/{slug}/pieces/manifest{query}",
    )
    assert response.status_code == 200
    return response.headers["etag"]


async def _band_with_one_part(api_client, async_session, fake_redis):
    """A board member, one instrument, one piece with one part."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    return fanfare, trumpet, piece


async def test_the_manifest_asks_to_be_revalidated(
    api_client, async_session, fake_redis
):
    """It carries a validator, and says to check before reusing the body."""
    fanfare, _, _ = await _band_with_one_part(api_client, async_session, fake_redis)

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/manifest")

    assert response.headers["etag"].startswith('"')
    assert response.headers["cache-control"] == "private, no-cache"


async def test_an_unchanged_manifest_answers_304_with_no_body(
    api_client, async_session, fake_redis
):
    """The whole point: a current client pays a round trip and no bytes."""
    fanfare, _, _ = await _band_with_one_part(api_client, async_session, fake_redis)
    tag = await _manifest_tag(api_client, fanfare.slug)

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/manifest",
        headers={"If-None-Match": tag},
    )

    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["etag"] == tag


async def test_a_validator_weakened_in_transit_still_matches(
    api_client, async_session, fake_redis
):
    """nginx marks the tag weak whenever it gzips, and clients send that back."""
    fanfare, _, _ = await _band_with_one_part(api_client, async_session, fake_redis)
    tag = await _manifest_tag(api_client, fanfare.slug)

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/manifest",
        headers={"If-None-Match": f"W/{tag}"},
    )

    assert response.status_code == 304


async def test_a_wildcard_validator_matches(api_client, async_session, fake_redis):
    """`*` means "whatever you have", which a manifest always has."""
    fanfare, _, _ = await _band_with_one_part(api_client, async_session, fake_redis)

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/manifest",
        headers={"If-None-Match": "*"},
    )

    assert response.status_code == 304


async def test_a_stale_validator_gets_the_whole_manifest(
    api_client, async_session, fake_redis
):
    """Negative control: no match means the body, not an empty answer."""
    fanfare, _, _ = await _band_with_one_part(api_client, async_session, fake_redis)

    response = await api_client.get(
        f"/api/fanfare/{fanfare.slug}/pieces/manifest",
        headers={"If-None-Match": '"something-else"'},
    )

    assert response.status_code == 200
    assert response.json()["pieces"]


async def test_adding_a_piece_changes_the_validator(
    api_client, async_session, fake_redis
):
    """A new piece is a new manifest."""
    fanfare, trumpet, _ = await _band_with_one_part(
        api_client, async_session, fake_redis
    )
    before = await _manifest_tag(api_client, fanfare.slug)

    await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Zombie", "parts_meta": _meta([trumpet.id])},
        files=[_pdf("Zombie - Trumpet.pdf")],
    )

    assert await _manifest_tag(api_client, fanfare.slug) != before


async def test_deleting_a_piece_changes_the_validator(
    api_client, async_session, fake_redis
):
    """A deletion moves no timestamp, which is why the counts are in there."""
    fanfare, trumpet, piece = await _band_with_one_part(
        api_client, async_session, fake_redis
    )
    await _seed_piece(async_session, fanfare.id, "Zombie", [(None, [trumpet])])
    before = await _manifest_tag(api_client, fanfare.slug)

    response = await api_client.delete(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    assert response.status_code == 204

    assert await _manifest_tag(api_client, fanfare.slug) != before


async def test_relabelling_a_part_changes_the_validator(
    api_client, async_session, fake_redis
):
    """The label is not in the manifest, but a client asking again is cheap."""
    fanfare, trumpet, piece = await _band_with_one_part(
        api_client, async_session, fake_redis
    )
    detail = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()
    before = await _manifest_tag(api_client, fanfare.slug)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={
            "title": "Caravan",
            "part_updates": json.dumps(
                [
                    {
                        "id": detail["parts"][0]["id"],
                        "instrument_ids": [str(trumpet.id)],
                        "label": "Bass",
                    }
                ]
            ),
        },
    )
    assert response.status_code == 200

    assert await _manifest_tag(api_client, fanfare.slug) != before


async def test_reassigning_a_part_to_another_desk_changes_the_validator(
    api_client, async_session, fake_redis
):
    """Which desk a part belongs to decides whether a filtered manifest lists it."""
    fanfare, trumpet, piece = await _band_with_one_part(
        api_client, async_session, fake_redis
    )
    tuba = await _add_instrument(async_session, fanfare.id, "Tuba")
    detail = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()
    before = await _manifest_tag(api_client, fanfare.slug, f"?instruments={trumpet.id}")

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={
            "title": "Caravan",
            "part_updates": json.dumps(
                [{"id": detail["parts"][0]["id"], "instrument_ids": [str(tuba.id)]}]
            ),
        },
    )
    assert response.status_code == 200

    after = await _manifest_tag(api_client, fanfare.slug, f"?instruments={trumpet.id}")
    assert after != before


async def test_removing_and_adding_a_part_changes_the_validator(
    api_client, async_session, fake_redis
):
    """One part out and one in leaves the count equal, so a count alone is not enough."""
    fanfare, trumpet, piece = await _band_with_one_part(
        api_client, async_session, fake_redis
    )
    detail = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()
    before = await _manifest_tag(api_client, fanfare.slug)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={
            "title": "Caravan",
            "remove_part_ids": [detail["parts"][0]["id"]],
            "new_parts_meta": _meta([trumpet.id]),
        },
        files=[_pdf("Caravan - Trumpet 2.pdf")],
    )
    assert response.status_code == 200

    assert await _manifest_tag(api_client, fanfare.slug) != before


async def test_deleting_an_instrument_with_parts_keeps_the_validator(
    api_client, async_session, fake_redis
):
    """An instrument with parts leaves the line-up, not the band: its parts keep
    their links, so the library a phone keeps offline has not changed."""
    fanfare, trumpet, _ = await _band_with_one_part(
        api_client, async_session, fake_redis
    )
    await _add_instrument(async_session, fanfare.id, "Tuba")
    before = await _manifest_tag(api_client, fanfare.slug)

    response = await api_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{trumpet.id}"
    )
    assert response.status_code == 204

    assert await _manifest_tag(api_client, fanfare.slug) == before


async def test_another_desk_gets_another_validator(
    api_client, async_session, fake_redis
):
    """Two filters are two bodies, so they must never share a tag."""
    fanfare, trumpet, _ = await _band_with_one_part(
        api_client, async_session, fake_redis
    )
    tuba = await _add_instrument(async_session, fanfare.id, "Tuba")

    trumpet_tag = await _manifest_tag(
        api_client, fanfare.slug, f"?instruments={trumpet.id}"
    )
    tuba_tag = await _manifest_tag(api_client, fanfare.slug, f"?instruments={tuba.id}")
    whole_tag = await _manifest_tag(api_client, fanfare.slug)

    assert len({trumpet_tag, tuba_tag, whole_tag}) == 3


async def test_a_new_signature_window_changes_the_validator(
    api_client, async_session, fake_redis, monkeypatch
):
    """Every URL in the body is signed as of the window's start."""
    fanfare, _, _ = await _band_with_one_part(api_client, async_session, fake_redis)
    before = await _manifest_tag(api_client, fanfare.slug)

    later = time.time() + storage.SIGNED_URL_WINDOW
    monkeypatch.setattr(pieces.time, "time", lambda: later)

    assert await _manifest_tag(api_client, fanfare.slug) != before


# --- Detail ---


async def test_get_piece_detail(api_client, async_session, fake_redis):
    """A piece shows its parts with their labels, instruments, files and thumbnails."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    tuba = await _add_instrument(async_session, fanfare.id, "Tuba")
    piece = await _seed_piece(
        async_session,
        fanfare.id,
        "Caravan",
        [("Trumpet 1", [trumpet]), (None, [tuba])],
    )

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["title"] == "Caravan"
    assert data["can_edit"] is True
    assert len(data["parts"]) == 2
    labels = {p["label"] for p in data["parts"]}
    assert labels == {"Trumpet 1", None}
    trumpet_part = next(p for p in data["parts"] if p["label"] == "Trumpet 1")
    assert trumpet_part["instrument_ids"] == [str(trumpet.id)]
    assert trumpet_part["filename"].startswith("/private-uploads/")
    # The client cannot build this from `filename` any more: a signature covers
    # the key, so appending the suffix voids it. It comes from the API or the
    # tile silently falls back to an icon for every part in the library.
    assert trumpet_part["thumbnail_url"] == f"{trumpet_part['filename']}.thumb.webp"


async def test_get_piece_lists_attachments_in_upload_order(
    api_client, async_session, fake_redis
):
    """A piece's attachments come back in the order they were sent."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [])
    sent = datetime(2027, 3, 1, 12, tzinfo=UTC)
    # Stored newest first, so the order of the rows is not the order sent.
    for name, minutes in (("second.mp3", 5), ("first.mp3", 0)):
        async_session.add(
            PieceAttachment(
                piece_id=piece.id,
                filename=name,
                original_name=name,
                content_type="audio/mpeg",
                created_at=sent + timedelta(minutes=minutes),
            )
        )

    await async_session.commit()

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")

    names = [a["original_name"] for a in response.json()["attachments"]]
    assert names == ["first.mp3", "second.mp3"]


async def test_get_piece_neighbors(api_client, async_session, fake_redis):
    """A piece links to the previous and next pieces in title order."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    await _seed_piece(async_session, fanfare.id, "Alpha", [(None, [trumpet])])
    bravo = await _seed_piece(async_session, fanfare.id, "Bravo", [(None, [trumpet])])
    await _seed_piece(async_session, fanfare.id, "Charlie", [(None, [trumpet])])

    data = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{bravo.id}")
    ).json()
    prev = (
        await api_client.get(
            f"/api/fanfare/{fanfare.slug}/pieces/{data['previous_id']}"
        )
    ).json()
    nxt = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{data['next_id']}")
    ).json()
    assert prev["title"] == "Alpha"
    assert nxt["title"] == "Charlie"


async def test_get_piece_neighbors_follow_its_state(
    api_client, async_session, fake_redis
):
    """The neighbours of an active piece are active, those of an archived one
    archived."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    await _seed_piece(async_session, fanfare.id, "Alpha", [(None, [trumpet])])
    bravo = await _seed_piece(
        async_session, fanfare.id, "Bravo", [(None, [trumpet])], is_active=False
    )
    charlie = await _seed_piece(
        async_session, fanfare.id, "Charlie", [(None, [trumpet])]
    )
    delta = await _seed_piece(
        async_session, fanfare.id, "Delta", [(None, [trumpet])], is_active=False
    )

    active = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{charlie.id}")
    ).json()
    archived = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{bravo.id}")
    ).json()

    assert active["is_active"] is True
    assert active["next_id"] is None
    assert archived["is_active"] is False
    assert archived["previous_id"] is None
    assert archived["next_id"] == str(delta.id)


async def test_get_piece_no_neighbors(api_client, async_session, fake_redis):
    """The only piece of a band has no previous or next piece."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    only = await _seed_piece(async_session, fanfare.id, "Solo", [(None, [trumpet])])

    data = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{only.id}")
    ).json()
    assert data["previous_id"] is None
    assert data["next_id"] is None


async def test_get_piece_arranger_serialization(api_client, async_session, fake_redis):
    """A member arranger comes with their profile, an outsider with a name only."""
    fanfare, user, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    user.avatar = "avatar.png"
    async_session.add(user)
    await async_session.commit()
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(
        async_session,
        fanfare.id,
        "Caravan",
        [(None, [trumpet])],
        arrangers=[
            PieceArrangerFactory(position=0, musician_id=musician.id),
            PieceArrangerFactory(position=1, name="Serge Karamasov"),
        ],
    )

    data = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()
    # The member's name comes off their profile, the outsider's off the row.
    assert data["arrangers"] == [
        {
            "musician_id": str(musician.id),
            "name": user.name,
            "avatar": "/uploads/avatar.png",
        },
        {"musician_id": None, "name": "Serge Karamasov", "avatar": None},
    ]


async def test_get_piece_without_arrangers(api_client, async_session, fake_redis):
    """A piece with no arranger gives an empty list."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Legacy", [(None, [trumpet])])

    data = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()
    assert data["arrangers"] == []
    assert data["can_edit"] is False


async def test_get_piece_not_found(api_client, async_session, fake_redis):
    """An unknown piece gives a 404."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{uuid4()}")
    assert response.status_code == 404


async def test_get_piece_other_fanfare(api_client, async_session, fake_redis):
    """A piece of another band gives a 404."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    other = FanfareFactory()
    async_session.add(other)
    await async_session.commit()
    trumpet = await _add_instrument(async_session, other.id, "Trumpet")
    piece = await _seed_piece(async_session, other.id, "Foreign", [(None, [trumpet])])

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    assert response.status_code == 404


async def test_get_piece_board_can_edit(api_client, async_session, fake_redis):
    """The board is told it can edit a piece."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    data = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()
    assert data["can_edit"] is True


async def test_get_piece_member_cannot_edit(api_client, async_session, fake_redis):
    """A plain member is told they cannot edit a piece."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    data = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()
    assert data["can_edit"] is False


# --- Create ---


async def test_create_piece(api_client, async_session, fake_redis):
    """A member adds a piece with its composer and a labelled part."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={
            "title": "Caravan",
            "composer": "Duke Ellington",
            "parts_meta": _meta([trumpet.id], labels=["Trumpet 1"]),
        },
        files=[_pdf("Caravan - Trumpet.pdf")],
    )
    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "Caravan"
    assert data["composer"] == "Duke Ellington"
    assert len(data["parts"]) == 1
    assert data["parts"][0]["instrument_ids"] == [str(trumpet.id)]
    assert data["parts"][0]["original_name"] == "Caravan - Trumpet.pdf"
    assert data["parts"][0]["label"] == "Trumpet 1"


async def test_create_piece_with_notes(api_client, async_session, fake_redis):
    """A piece can be added with its notes."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={
            "title": "Caravan",
            "notes": "Intro twice",
            "parts_meta": _meta([trumpet.id]),
        },
        files=[_pdf("Caravan - Trumpet.pdf")],
    )

    assert response.status_code == 201
    assert response.json()["notes"] == "Intro twice"


async def test_create_piece_multi_instrument_part(
    api_client, async_session, fake_redis
):
    """A part can be for several instruments."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    alto = await _add_instrument(async_session, fanfare.id, "Alto Sax")
    tenor = await _add_instrument(async_session, fanfare.id, "Tenor Sax")

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={
            "title": "Caravan",
            "parts_meta": _meta([alto.id, tenor.id]),
        },
        files=[_pdf("Caravan - Sax.pdf")],
    )
    assert response.status_code == 201
    ids = set(response.json()["parts"][0]["instrument_ids"])
    assert ids == {str(alto.id), str(tenor.id)}


async def test_create_piece_requires_a_file(api_client, async_session, fake_redis):
    """A piece with no file is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Empty", "parts_meta": "[]"},
    )
    assert response.status_code == 400


async def test_create_piece_too_many_parts(
    api_client, async_session, fake_redis, monkeypatch
):
    """A piece with more parts than the limit is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    monkeypatch.setattr(piece_service, "MAX_PARTS_PER_PIECE", 1)

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([trumpet.id], [trumpet.id])},
        files=[_pdf("a.pdf"), _pdf("b.pdf")],
    )
    assert response.status_code == 400


async def test_create_piece_meta_length_mismatch(api_client, async_session, fake_redis):
    """A piece is refused when the part details do not match the files sent."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
        files=[_pdf("a.pdf"), _pdf("b.pdf")],
    )
    assert response.status_code == 400


async def test_create_piece_invalid_meta_json(api_client, async_session, fake_redis):
    """A piece is refused when the part details are not valid JSON."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": "{not json"},
        files=[_pdf("a.pdf")],
    )
    assert response.status_code == 400


async def test_create_piece_meta_not_a_list(api_client, async_session, fake_redis):
    """A piece is refused when the part details are not a list."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": json.dumps({"a": 1})},
        files=[_pdf("a.pdf")],
    )
    assert response.status_code == 400


async def test_create_piece_unknown_instrument(api_client, async_session, fake_redis):
    """A part for an unknown instrument is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([uuid4()])},
        files=[_pdf("a.pdf")],
    )
    assert response.status_code == 400


async def test_create_piece_part_without_instrument(
    api_client, async_session, fake_redis
):
    """A part with no instrument is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([])},
        files=[_pdf("a.pdf")],
    )
    assert response.status_code == 400


async def test_create_piece_rejects_non_pdf(api_client, async_session, fake_redis):
    """A part that is not a PDF is refused, with the file name in the error."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
        files=[("files", ("a.png", BytesIO(files.PNG), "image/png"))],
    )
    assert response.status_code == 400
    assert response.json()["code"] == "pdf_required"
    assert response.json()["params"] == {"name": "a.png"}


async def test_create_piece_file_too_large(
    api_client, async_session, fake_redis, monkeypatch
):
    """A part larger than the size limit is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    monkeypatch.setattr(settings, "max_attachment_size", 10)
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
        files=[_pdf("big.pdf", size=100)],
    )
    assert response.status_code == 400


# --- Edit ---


async def test_edit_piece_rename(api_client, async_session, fake_redis):
    """The board changes the title and the composer of a piece."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan (v2)", "composer": "Ellington"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["title"] == "Caravan (v2)"
    assert data["composer"] == "Ellington"


async def test_edit_piece_without_a_composer_removes_it(
    api_client, async_session, fake_redis
):
    """The whole form, as older clients send it: no composer means none."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    url = f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"
    await api_client.patch(url, data={"title": "Caravan", "composer": "Ellington"})

    response = await api_client.patch(url, data={"title": "Caravan"})

    assert response.json()["composer"] is None


async def test_a_partial_edit_keeps_what_it_leaves_out(
    api_client, async_session, fake_redis
):
    """A field saved on its own leaves the title and composer as they are, so
    it never overwrites what someone else changed meanwhile."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    url = f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"
    await api_client.patch(url, data={"title": "Caravan", "composer": "Ellington"})

    response = await api_client.patch(
        url, data={"partial": "true", "is_active": "false"}
    )

    assert response.status_code == 200
    assert response.json()["title"] == "Caravan"
    assert response.json()["composer"] == "Ellington"


async def test_a_partial_edit_with_an_empty_composer_removes_it(
    api_client, async_session, fake_redis
):
    """A partial edit with an empty composer removes it and keeps the title."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    url = f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"
    await api_client.patch(url, data={"title": "Caravan", "composer": "Ellington"})

    response = await api_client.patch(url, data={"partial": "true", "composer": ""})

    assert response.status_code == 200
    assert response.json()["composer"] is None
    assert response.json()["title"] == "Caravan"


async def test_edit_piece_sets_it_aside(api_client, async_session, fake_redis):
    """The board marks a piece inactive, and a later edit leaves that alone."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    url = f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"

    set_aside = await api_client.patch(
        url, data={"title": "Caravan", "is_active": "false"}
    )
    renamed = await api_client.patch(url, data={"title": "Caravan (v2)"})

    assert set_aside.json()["is_active"] is False
    assert renamed.json()["is_active"] is False


async def test_edit_piece_reassign_part(api_client, async_session, fake_redis):
    """The board changes the instrument and the label of a part."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    tuba = await _add_instrument(async_session, fanfare.id, "Tuba")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    detail = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()
    part_id = detail["parts"][0]["id"]

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={
            "title": "Caravan",
            "part_updates": json.dumps(
                [{"id": part_id, "instrument_ids": [str(tuba.id)], "label": "Bass"}]
            ),
        },
    )
    assert response.status_code == 200
    part = response.json()["parts"][0]
    assert part["instrument_ids"] == [str(tuba.id)]
    assert part["label"] == "Bass"


async def test_edit_piece_remove_and_add(api_client, async_session, fake_redis):
    """The board removes a part and adds a new one in the same edit."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    tuba = await _add_instrument(async_session, fanfare.id, "Tuba")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    detail = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()
    old_part_id = detail["parts"][0]["id"]

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={
            "title": "Caravan",
            "remove_part_ids": [old_part_id],
            "new_parts_meta": _meta([tuba.id]),
        },
        files=[_pdf("Caravan - Tuba.pdf")],
    )
    assert response.status_code == 200
    parts = response.json()["parts"]
    assert len(parts) == 1
    assert parts[0]["instrument_ids"] == [str(tuba.id)]


async def test_edit_piece_forbidden_for_a_member(api_client, async_session, fake_redis):
    """A plain member cannot edit a piece."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Hacked"},
    )
    assert response.status_code == 403


async def test_a_credited_member_can_edit_and_delete_the_piece(
    api_client, async_session, fake_redis
):
    """A member credited as an arranger edits the piece and may delete it."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(
        async_session,
        fanfare.id,
        "Caravan",
        [(None, [trumpet])],
        arrangers=[PieceArrangerFactory(position=0, musician_id=musician.id)],
    )
    url = f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"

    assert (await api_client.get(url)).json()["can_edit"] is True
    edited = await api_client.patch(url, data={"partial": "true", "title": "Mine"})
    assert edited.status_code == 200
    # A fresh request reads the piece from the database, as in production,
    # where each request has its own session: nothing is left loaded.
    async_session.expire_all()
    assert (await api_client.delete(url)).status_code == 204


async def test_a_name_credited_like_a_member_gives_no_rights(
    api_client, async_session, fake_redis
):
    """Only a credit tied to the member counts, not one that bears a name."""
    fanfare, user, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(
        async_session,
        fanfare.id,
        "Caravan",
        [(None, [trumpet])],
        arrangers=[PieceArrangerFactory(position=0, name=user.name)],
    )
    url = f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"

    assert (await api_client.get(url)).json()["can_edit"] is False
    assert (await api_client.patch(url, data={"title": "X"})).status_code == 403


async def test_notes_too_long_are_refused(api_client, async_session, fake_redis):
    """Notes longer than the limit are refused, not cut short."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"partial": "true", "notes": "x" * (piece_schemas.NOTES_MAX + 1)},
    )

    assert response.status_code == 422


async def test_notes_are_kept_when_left_out_and_removed_when_empty(
    api_client, async_session, fake_redis
):
    """Notes change only when sent: older clients know nothing of them."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    url = f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"

    written = await api_client.patch(
        url, data={"partial": "true", "notes": "  Bridge twice  "}
    )
    assert written.json()["notes"] == "Bridge twice"
    kept = await api_client.patch(url, data={"title": "Caravan", "composer": ""})
    assert kept.json()["notes"] == "Bridge twice"
    removed = await api_client.patch(url, data={"partial": "true", "notes": ""})
    assert removed.json()["notes"] is None


async def test_create_piece_with_duration(api_client, async_session, fake_redis):
    """A piece can be added with its duration, or with an empty one."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    url = f"/api/fanfare/{fanfare.slug}/pieces"

    timed = await api_client.post(
        url,
        data={
            "title": "Caravan",
            "duration_seconds": "270",
            "parts_meta": _meta([trumpet.id]),
        },
        files=[_pdf("Caravan - Trumpet.pdf")],
    )
    untimed = await api_client.post(
        url,
        data={
            "title": "Pata Pata",
            "duration_seconds": "",
            "parts_meta": _meta([trumpet.id]),
        },
        files=[_pdf("Pata Pata - Trumpet.pdf")],
    )

    assert timed.json()["duration_seconds"] == 270
    assert untimed.json()["duration_seconds"] is None


async def test_duration_is_kept_when_left_out_and_removed_when_empty(
    api_client, async_session, fake_redis
):
    """A duration changes only when sent: older clients know nothing of it."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    url = f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"

    written = await api_client.patch(
        url, data={"partial": "true", "duration_seconds": "270"}
    )
    assert written.json()["duration_seconds"] == 270
    kept = await api_client.patch(url, data={"title": "Caravan", "composer": ""})
    assert kept.json()["duration_seconds"] == 270
    assert (await api_client.get(url)).json()["duration_seconds"] == 270
    removed = await api_client.patch(
        url, data={"partial": "true", "duration_seconds": ""}
    )
    assert removed.json()["duration_seconds"] is None


@pytest.mark.parametrize(
    "value", ["0", "-5", str(piece_schemas.DURATION_MAX + 1), "4:30"]
)
async def test_duration_out_of_range_is_refused(
    api_client, async_session, fake_redis, value
):
    """A duration must be a whole number of seconds, above zero, under 100 min."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"partial": "true", "duration_seconds": value},
    )

    assert response.status_code == 422


async def test_edit_piece_board_can_edit_any(api_client, async_session, fake_redis):
    """The board can edit a piece it did not add."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Curated"},
    )
    assert response.status_code == 200
    assert (await async_session.get(Piece, piece.id)).title == "Curated"


async def test_edit_piece_not_found(api_client, async_session, fake_redis):
    """Editing an unknown piece gives a 404."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{uuid4()}",
        data={"title": "X"},
    )
    assert response.status_code == 404


async def test_edit_piece_remove_unknown_part(api_client, async_session, fake_redis):
    """Removing an unknown part gives a 404."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "remove_part_ids": [str(uuid4())]},
    )
    assert response.status_code == 404


async def test_edit_piece_update_unknown_part(api_client, async_session, fake_redis):
    """Changing an unknown part gives a 404."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={
            "title": "Caravan",
            "part_updates": json.dumps(
                [{"id": str(uuid4()), "instrument_ids": [str(trumpet.id)]}]
            ),
        },
    )
    assert response.status_code == 404


async def test_edit_piece_cannot_remove_all_parts(
    api_client, async_session, fake_redis
):
    """An edit that removes every part is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    detail = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "remove_part_ids": [detail["parts"][0]["id"]]},
    )
    assert response.status_code == 400


async def test_edit_piece_too_many_parts(
    api_client, async_session, fake_redis, monkeypatch
):
    """An edit that goes over the part limit is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    monkeypatch.setattr(piece_service, "MAX_PARTS_PER_PIECE", 1)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "new_parts_meta": _meta([trumpet.id])},
        files=[_pdf("extra.pdf")],
    )
    assert response.status_code == 400


async def test_edit_piece_new_meta_mismatch(api_client, async_session, fake_redis):
    """An edit is refused when the new part details do not match the files sent."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "new_parts_meta": "[]"},
        files=[_pdf("extra.pdf")],
    )
    assert response.status_code == 400


async def test_edit_piece_invalid_part_updates_json(
    api_client, async_session, fake_redis
):
    """An edit is refused when the part changes are not valid JSON."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "part_updates": "nope"},
    )
    assert response.status_code == 400


async def _add_musician(session, fanfare_id, *, is_board=False):
    user = UserFactory()
    session.add(user)
    await session.commit()
    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare_id,
        role=MusicianRole.BOARD if is_board else MusicianRole.MEMBER,
    )
    session.add(musician)
    await session.commit()
    return musician


def _arrangers(*entries):
    """Serialize an arranger list the way the form field carries it."""
    return json.dumps(
        [
            {"musician_id": str(e)} if not isinstance(e, str) else {"name": e}
            for e in entries
        ]
    )


async def test_edit_piece_replaces_arrangers(api_client, async_session, fake_redis):
    """An edit with arrangers replaces the previous ones, in the order given."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(
        async_session,
        fanfare.id,
        "Caravan",
        [(None, [trumpet])],
        arrangers=[PieceArrangerFactory(musician_id=musician.id)],
    )
    other = await _add_musician(async_session, fanfare.id)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "arrangers": _arrangers(other.id, "Serge Karamasov")},
    )
    assert response.status_code == 200
    credits = response.json()["arrangers"]
    assert [c["musician_id"] for c in credits] == [str(other.id), None]
    assert credits[1]["name"] == "Serge Karamasov"


async def test_edit_piece_without_the_field_keeps_arrangers(
    api_client, async_session, fake_redis
):
    """An edit without arrangers keeps the current ones."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(
        async_session,
        fanfare.id,
        "Caravan",
        [(None, [trumpet])],
        arrangers=[PieceArrangerFactory(musician_id=musician.id)],
    )

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan"},
    )
    assert response.status_code == 200
    assert [c["musician_id"] for c in response.json()["arrangers"]] == [
        str(musician.id)
    ]


async def test_edit_piece_clears_arrangers(api_client, async_session, fake_redis):
    """An edit with an empty arranger list removes them all."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(
        async_session,
        fanfare.id,
        "Caravan",
        [(None, [trumpet])],
        arrangers=[PieceArrangerFactory(musician_id=musician.id)],
    )

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "arrangers": "[]"},
    )
    assert response.status_code == 200
    assert response.json()["arrangers"] == []


async def test_edit_piece_unknown_arranger(api_client, async_session, fake_redis):
    """An arranger who is not a known musician gives a 404."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "arrangers": _arrangers(uuid4())},
    )
    assert response.status_code == 404


async def test_edit_piece_arranger_from_another_band(
    api_client, async_session, fake_redis
):
    """A musician of another band cannot be an arranger, and gives a 404."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    other_band = FanfareFactory()
    async_session.add(other_band)
    await async_session.commit()
    outsider = await _add_musician(async_session, other_band.id)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "arrangers": _arrangers(outsider.id)},
    )
    assert response.status_code == 404


async def test_edit_piece_drops_repeated_arrangers(
    api_client, async_session, fake_redis
):
    """An arranger given twice is kept once."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={
            "title": "Caravan",
            "arrangers": _arrangers(
                musician.id, musician.id, "Serge Karamasov", "Serge Karamasov"
            ),
        },
    )
    assert response.status_code == 200
    assert len(response.json()["arrangers"]) == 2


@pytest.mark.parametrize(
    "entry",
    [
        {},
        {"musician_id": None, "name": "  "},
        {"musician_id": str(uuid4()), "name": "Serge Karamasov"},
    ],
)
async def test_edit_piece_arranger_is_a_member_or_a_name(
    api_client, async_session, fake_redis, entry
):
    """An arranger must be either a member or a name, not both or neither."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "arrangers": json.dumps([entry])},
    )
    assert response.status_code == 400


async def test_edit_piece_too_many_arrangers(
    api_client, async_session, fake_redis, monkeypatch
):
    """An edit with more arrangers than the limit is refused."""
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    monkeypatch.setattr(piece_service, "MAX_ARRANGERS_PER_PIECE", 1)

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={
            "title": "Caravan",
            "arrangers": _arrangers(musician.id, "Serge Karamasov"),
        },
    )
    assert response.status_code == 400


# --- Delete ---


async def test_delete_piece(api_client, async_session, fake_redis, private_storage_dir):
    """The board deletes a piece, and its part files go with it."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    created = (
        await api_client.post(
            f"/api/fanfare/{fanfare.slug}/pieces",
            data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
            files=[_pdf("Caravan - Trumpet.pdf")],
        )
    ).json()
    disk_name = created["parts"][0]["filename"].removeprefix("/private-uploads/")
    assert (private_storage_dir / disk_name).exists()

    response = await api_client.delete(
        f"/api/fanfare/{fanfare.slug}/pieces/{created['id']}"
    )
    assert response.status_code == 204
    assert not (private_storage_dir / disk_name).exists()

    gone = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{created['id']}")
    assert gone.status_code == 404


async def test_delete_piece_forbidden(api_client, async_session, fake_redis):
    """A plain member cannot delete a piece."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.delete(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    assert_refused(response, 403, "forbidden", "Not allowed")
    assert await async_session.get(Piece, piece.id) is not None


async def test_delete_piece_not_found(api_client, async_session, fake_redis):
    """Deleting an unknown piece gives a 404."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )

    response = await api_client.delete(f"/api/fanfare/{fanfare.slug}/pieces/{uuid4()}")
    assert_refused(response, 404, "not_found")


async def test_deleting_an_instrument_keeps_its_part_link(
    api_client, async_session, fake_redis
):
    """The part stays written for the instrument taken off the line-up."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    tuba = await _add_instrument(async_session, fanfare.id, "Tuba")
    piece = await _seed_piece(
        async_session, fanfare.id, "Caravan", [(None, [trumpet, tuba])]
    )

    response = await api_client.delete(
        f"/api/fanfare/{fanfare.slug}/instruments/{tuba.id}"
    )
    assert response.status_code == 204

    detail = (
        await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")
    ).json()
    assert sorted(detail["parts"][0]["instrument_ids"]) == sorted(
        [str(trumpet.id), str(tuba.id)]
    )


# --- Attachments ---


def _att(name: str, content_type: str = "application/octet-stream", size: int = 16):
    return ("attachments", (name, BytesIO(b"x" * size), content_type))


async def test_create_piece_with_attachment(
    api_client, async_session, fake_redis, private_storage_dir
):
    """A file that is not a part is stored as an attachment, under its original name."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
        files=[_pdf("Caravan - Trumpet.pdf"), _att("Caravan - Conductor.mscz")],
    )
    assert response.status_code == 201
    attachments = response.json()["attachments"]
    assert len(attachments) == 1
    assert attachments[0]["original_name"] == "Caravan - Conductor.mscz"
    assert attachments[0]["content_type"] == "application/octet-stream"
    # Nothing recognised the bytes, so the stored name says so rather than
    # repeating an extension the client chose. The real one survives above, and
    # is what a download restores.
    assert attachments[0]["filename"].endswith(".bin")
    disk_name = attachments[0]["filename"].removeprefix("/private-uploads/")
    assert (private_storage_dir / disk_name).exists()


async def test_create_piece_attachment_cannot_be_named_html(
    api_client, async_session, fake_redis
):
    """A page uploaded here is kept, but never under a name that would run it.

    Attachments to a piece take any format on purpose, so this upload is not
    refused — what protects the media domain is that the stored name comes from
    the bytes, and nothing recognises an HTML document, so it lands as `.bin`.
    Served under that name it is a download, not a script on our own site.
    """
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
        files=[
            _pdf("a.pdf"),
            ("attachments", ("evil.html", BytesIO(files.HTML), "text/html")),
        ],
    )

    assert response.status_code == 201
    attachment = response.json()["attachments"][0]
    assert attachment["filename"].endswith(".bin")
    assert attachment["content_type"] == "application/octet-stream"


async def test_create_piece_too_many_attachments(api_client, async_session, fake_redis):
    """A piece with more attachments than the limit is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    extra = [_att(f"a{i}.mscz") for i in range(PIECE_FILES.max_count + 1)]

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
        files=[_pdf("a.pdf"), *extra],
    )
    assert response.status_code == 400
    assert response.json()["code"] == "too_many_attachments"
    assert response.json()["params"] == {"max": PIECE_FILES.max_count}


async def test_create_piece_attachment_too_large(
    api_client, async_session, fake_redis, monkeypatch
):
    """An attachment larger than the size limit is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    monkeypatch.setattr(settings, "max_attachment_size", 50)
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
        files=[_pdf("a.pdf"), _att("big.mscz", size=100)],
    )
    assert response.status_code == 400


async def test_create_piece_part_stored_with_pdf_extension(
    api_client, async_session, fake_redis
):
    """A PDF part with a spoofed filename is stored as .pdf, not .html."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
        files=[("files", ("evil.html", BytesIO(files.PDF), "application/pdf"))],
    )
    assert response.status_code == 201
    assert response.json()["parts"][0]["filename"].endswith(".pdf")


async def test_edit_piece_add_attachment(api_client, async_session, fake_redis):
    """The board adds an attachment to a piece."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan"},
        files=[_att("Caravan - Conductor.mscz")],
    )
    assert response.status_code == 200
    assert len(response.json()["attachments"]) == 1


async def test_edit_piece_remove_attachment(
    api_client, async_session, fake_redis, private_storage_dir
):
    """Removing one attachment deletes its file and keeps the others."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    created = (
        await api_client.post(
            f"/api/fanfare/{fanfare.slug}/pieces",
            data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
            files=[
                _pdf("Caravan - Trumpet.pdf"),
                _att("Caravan - Conductor.mscz"),
                _att("Caravan - Reference.mp3", "audio/mpeg"),
            ],
        )
    ).json()
    removed, kept = created["attachments"]
    removed_disk = removed["filename"].removeprefix("/private-uploads/")
    kept_disk = kept["filename"].removeprefix("/private-uploads/")
    assert (private_storage_dir / removed_disk).exists()
    assert (private_storage_dir / kept_disk).exists()

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{created['id']}",
        data={"title": "Caravan", "remove_attachment_ids": [removed["id"]]},
    )
    assert response.status_code == 200
    remaining = response.json()["attachments"]
    assert len(remaining) == 1
    assert remaining[0]["id"] == kept["id"]
    assert not (private_storage_dir / removed_disk).exists()
    assert (private_storage_dir / kept_disk).exists()


async def test_edit_piece_remove_unknown_attachment(
    api_client, async_session, fake_redis
):
    """Removing an unknown attachment gives a 404."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "remove_attachment_ids": [str(uuid4())]},
    )
    assert response.status_code == 404


async def test_edit_piece_too_many_attachments(api_client, async_session, fake_redis):
    """An edit that goes over the attachment limit is refused."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])
    extra = [_att(f"a{i}.mscz") for i in range(PIECE_FILES.max_count + 1)]

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan"},
        files=extra,
    )
    assert response.status_code == 400


async def test_delete_piece_removes_attachment_files(
    api_client, async_session, fake_redis, private_storage_dir
):
    """Deleting a piece deletes its attachment files."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    created = (
        await api_client.post(
            f"/api/fanfare/{fanfare.slug}/pieces",
            data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
            files=[_pdf("Caravan - Trumpet.pdf"), _att("Caravan - Conductor.mscz")],
        )
    ).json()
    disk_name = created["attachments"][0]["filename"].removeprefix("/private-uploads/")
    assert (private_storage_dir / disk_name).exists()

    response = await api_client.delete(
        f"/api/fanfare/{fanfare.slug}/pieces/{created['id']}"
    )
    assert response.status_code == 204
    assert not (private_storage_dir / disk_name).exists()


async def test_an_invited_account_is_never_named_as_an_arranger(
    api_client, async_session, fake_redis
):
    """Crediting somebody who never accepted must not read back their name.

    A credit goes to a member of the band, past or present. An invitation is
    none, and the name on the account behind it would tell the board the
    address belongs to somebody.
    """
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Caravan", [(None, [trumpet])])

    invitee = UserFactory(name="Camille Dupont", email="camille@example.com")
    async_session.add(invitee)
    await async_session.commit()
    pending = InvitationFactory(
        user_id=invitee.id,
        fanfare_id=fanfare.id,
        identifier="camille@example.com",
    )
    async_session.add(pending)
    await async_session.commit()

    # Crediting them is refused outright.
    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
        data={"title": "Caravan", "arrangers": _arrangers(pending.id)},
    )
    assert response.status_code == 404


async def test_a_nameless_profile_does_not_break_reading_the_piece(
    api_client, async_session, fake_redis
):
    """A credit whose profile has no name still validates for every reader.

    Accounts created by invitation carry `name=""` until their owner sets one,
    and a credited member stores no name of their own, so the response field had
    nothing to fill it — and the failure hit whoever read the piece, not the
    board member who entered the credit.
    """
    fanfare, _, musician = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    nameless = UserFactory(name="", email="nameless@example.com")
    async_session.add(nameless)
    await async_session.commit()
    credited = MusicianFactory(user_id=nameless.id, fanfare_id=fanfare.id)
    async_session.add(credited)
    await async_session.commit()

    piece = await _seed_piece(
        async_session,
        fanfare.id,
        "Caravan",
        [(None, [trumpet])],
        arrangers=[PieceArrangerFactory(musician_id=credited.id)],
    )

    response = await api_client.get(f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}")

    assert response.status_code == 200
    assert response.json()["arrangers"][0]["name"] == ""


# --- Instruments off the line-up ---


async def _instruments_of(session: AsyncSession, fanfare_id):
    """The band's instruments by kind, line-up or not."""
    result = await session.execute(
        select(Instrument).where(Instrument.fanfare_id == fanfare_id)
    )
    return {i.kind: i for i in result.scalars().all()}


async def test_a_part_for_an_instrument_the_band_does_not_play(
    api_client, async_session, fake_redis
):
    """A part written for the conductor adds the conductor off the line-up."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    meta = json.dumps([{"instrument_kinds": ["CONDUCTOR"], "label": None}])

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": meta},
        files=[_pdf("Caravan - Full score.pdf")],
    )

    assert response.status_code == 201
    conductor = (await _instruments_of(async_session, fanfare.id))["CONDUCTOR"]
    assert conductor.on_line_up is False
    assert response.json()["parts"][0]["instrument_ids"] == [str(conductor.id)]


async def test_a_kind_the_band_has_reuses_its_instrument(
    api_client, async_session, fake_redis
):
    """A kind the band already has links to it, on the line-up or not, and
    adds no second instrument."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    meta = json.dumps(
        [
            {
                "instrument_ids": [str(trumpet.id)],
                "instrument_kinds": ["TRUMPET", "CONDUCTOR"],
                "label": None,
            },
            {"instrument_kinds": ["CONDUCTOR"], "label": None},
        ]
    )

    response = await api_client.post(
        f"/api/fanfare/{fanfare.slug}/pieces",
        data={"title": "Caravan", "parts_meta": meta},
        files=[_pdf("Caravan - Trumpet.pdf"), _pdf("Caravan - Score.pdf")],
    )

    assert response.status_code == 201
    instruments = await _instruments_of(async_session, fanfare.id)
    assert set(instruments) == {"TRUMPET", "CONDUCTOR"}
    first, second = response.json()["parts"]
    assert str(trumpet.id) in first["instrument_ids"]
    assert first["instrument_ids"][-1] == second["instrument_ids"][0]


async def test_an_existing_part_moves_to_an_instrument_the_band_does_not_play(
    api_client, async_session, fake_redis
):
    """Editing a part can point it at the conductor."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    created = (
        await api_client.post(
            f"/api/fanfare/{fanfare.slug}/pieces",
            data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
            files=[_pdf("Caravan - Trumpet.pdf")],
        )
    ).json()
    part_id = created["parts"][0]["id"]
    updates = json.dumps(
        [{"id": part_id, "instrument_kinds": ["CONDUCTOR"], "label": None}]
    )

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{created['id']}",
        data={"part_updates": updates},
    )

    assert response.status_code == 200
    conductor = (await _instruments_of(async_session, fanfare.id))["CONDUCTOR"]
    assert response.json()["parts"][0]["instrument_ids"] == [str(conductor.id)]


async def test_an_instrument_off_the_line_up_goes_with_its_last_part(
    api_client, async_session, fake_redis
):
    """Retagging the only conductor part drops the conductor: it was there for
    that sheet music only."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    meta = json.dumps([{"instrument_kinds": ["CONDUCTOR"], "label": None}])
    created = (
        await api_client.post(
            f"/api/fanfare/{fanfare.slug}/pieces",
            data={"title": "Caravan", "parts_meta": meta},
            files=[_pdf("Caravan - Score.pdf")],
        )
    ).json()
    updates = json.dumps(
        [
            {
                "id": created["parts"][0]["id"],
                "instrument_ids": [str(trumpet.id)],
                "label": None,
            }
        ]
    )

    response = await api_client.patch(
        f"/api/fanfare/{fanfare.slug}/pieces/{created['id']}",
        data={"part_updates": updates},
    )

    assert response.status_code == 200
    assert "CONDUCTOR" not in await _instruments_of(async_session, fanfare.id)


async def test_a_new_piece_is_announced_to_the_band(
    api_client, async_session, fake_redis, held_at_once
):
    """Adding a piece tells the band, but not the musician who added it."""
    fanfare, user, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=False
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")

    with patch.object(
        held_notifications, "notify_library_change", new=AsyncMock()
    ) as notify:
        response = await api_client.post(
            f"/api/fanfare/{fanfare.slug}/pieces",
            data={"title": "Zombie", "parts_meta": _meta([trumpet.id])},
            files=[_pdf("Zombie.pdf")],
        )

    _session, kind, fanfare_id, page, name, actor = notify.await_args.args
    piece_id = response.json()["id"]
    assert (kind, fanfare_id, page, name, actor) == (
        PIECE_CREATED,
        fanfare.id,
        f"partitions/{piece_id}",
        "Zombie",
        user.id,
    )


@pytest.mark.parametrize(
    ("was_active", "is_active"), [(True, "false"), (False, "true")]
)
async def test_the_archives_wait_before_reaching_the_band(
    api_client, async_session, fake_redis, was_active, is_active
):
    """Archiving a piece, or bringing it back, holds the news for later."""
    fanfare, user, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(
        async_session, fanfare.id, "Zombie", [(None, [trumpet])], is_active=was_active
    )

    with patch.object(pieces, "schedule_held", new_callable=AsyncMock) as schedule:
        await api_client.patch(
            f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}",
            data={"title": "Zombie", "is_active": is_active},
        )

    held = (await async_session.execute(select(PendingNotification))).scalar_one()
    assert (held.topic, held.subject_id) == (HeldTopic.PIECE_STATE, piece.id)
    assert (held.before, held.actor_user_id) == (was_active, user.id)
    schedule.assert_awaited_once_with(HeldTopic.PIECE_STATE, piece.id, held.change_id)


async def test_an_undone_archive_keeps_the_state_before_the_first_tap(
    api_client, async_session, fake_redis
):
    """Archiving then restoring at once leaves the first state for the check."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(async_session, fanfare.id, "Zombie", [(None, [trumpet])])
    url = f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"

    with patch.object(pieces, "schedule_held", new_callable=AsyncMock) as schedule:
        await api_client.patch(url, data={"title": "Zombie", "is_active": "false"})
        await api_client.patch(url, data={"title": "Zombie", "is_active": "true"})

    held = (await async_session.execute(select(PendingNotification))).scalar_one()
    await async_session.refresh(held)
    first, last = (call.args[2] for call in schedule.await_args_list)
    assert held.before is True
    assert first != last == held.change_id


async def test_an_edit_that_keeps_the_piece_where_it_is_tells_nobody(
    api_client, async_session, fake_redis
):
    """Renaming a piece, or archiving one already archived, sends nothing."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    piece = await _seed_piece(
        async_session, fanfare.id, "Zombie", [(None, [trumpet])], is_active=False
    )
    url = f"/api/fanfare/{fanfare.slug}/pieces/{piece.id}"

    with patch.object(pieces, "schedule_held", new_callable=AsyncMock) as schedule:
        await api_client.patch(url, data={"title": "Zombie (v2)"})
        await api_client.patch(url, data={"title": "Zombie", "is_active": "false"})

    schedule.assert_not_awaited()


@pytest.mark.parametrize("change", ["edit", "delete"])
async def test_a_failed_commit_keeps_the_piece_files(
    api_client,
    async_session,
    fake_redis,
    private_storage_dir,
    failing_commit,
    change: str,
):
    """Files removed with a part or a piece stay when the change is not saved."""
    fanfare, _, _ = await setup_member(
        async_session, fake_redis, api_client, is_board=True
    )
    trumpet = await _add_instrument(async_session, fanfare.id, "Trumpet")
    created = (
        await api_client.post(
            f"/api/fanfare/{fanfare.slug}/pieces",
            data={"title": "Caravan", "parts_meta": _meta([trumpet.id])},
            files=[_pdf("Caravan - Trumpet.pdf"), _att("Caravan - Conductor.mscz")],
        )
    ).json()
    before = files.stored(private_storage_dir)
    url = f"/api/fanfare/{fanfare.slug}/pieces/{created['id']}"
    failing_commit()

    with pytest.raises(RuntimeError):
        if change == "edit":
            await api_client.patch(
                url,
                data={
                    "title": "Caravan",
                    "remove_attachment_ids": [created["attachments"][0]["id"]],
                },
            )
        else:
            await api_client.delete(url)

    assert files.stored(private_storage_dir) == before
