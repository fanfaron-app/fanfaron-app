from datetime import UTC, datetime, timedelta
from io import BytesIO
from unittest.mock import AsyncMock, patch
from uuid import UUID, uuid4, uuid7

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.config import settings
from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    Announcement,
    AnnouncementAttachment,
    EventOrganizer,
    MusicianRole,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests import files
from tests.factories import (
    AnnouncementFactory,
    FanfareFactory,
    MusicianFactory,
    UserFactory,
)


@pytest.fixture
async def fake_redis():
    """An in-memory Redis for the test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def test_client(async_session: AsyncSession, fake_redis):
    """Yield an HTTP client that uses the test session and the fake Redis."""

    async def override_session():
        yield async_session

    async def override_redis():
        return fake_redis

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_redis] = override_redis

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as client:
        yield client

    app.dependency_overrides.clear()


async def _setup_member(
    session: AsyncSession, fake_redis, client: AsyncClient, *, is_board=False
):
    """Create a fanfare with an active non-pending musician and authenticate."""
    fanfare = FanfareFactory()
    user = UserFactory()
    session.add_all([fanfare, user])
    await session.commit()

    musician = MusicianFactory(
        user_id=user.id,
        fanfare_id=fanfare.id,
        role=MusicianRole.BOARD if is_board else MusicianRole.MEMBER,
    )
    session.add(musician)
    await session.commit()

    session_id = await create_session(fake_redis, user.id)
    client.cookies.set(SESSION_COOKIE, session_id)

    return fanfare, user, musician


@pytest.mark.asyncio
async def test_announcement_hides_the_contact_of_a_departed_author(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An announcement outlives its author's membership; their contact details
    should not. Checked from a board seat, the viewer that bypasses the
    sharing flags."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    author_user = UserFactory(
        name="Former Member",
        email="former@example.com",
        phone="+33600000007",
        avatar="former.png",
    )
    async_session.add(author_user)
    await async_session.commit()

    author = MusicianFactory(
        user_id=author_user.id,
        fanfare_id=fanfare.id,
        left_at=datetime.now(UTC),
    )
    async_session.add(author)
    await async_session.commit()

    announcement = AnnouncementFactory(fanfare_id=fanfare.id, author_id=author.id)
    async_session.add(announcement)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/announcements")
    assert response.status_code == 200

    item = response.json()["items"][0]
    assert item["author_name"] == "Former Member"
    assert item["author_has_left"] is True
    assert item["author_email"] is None
    assert item["author_phone"] is None
    assert item["author_avatar"] is None


# --- CRUD ---


@pytest.mark.asyncio
async def test_create_announcement_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can post an announcement, and the reply shows its author."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"title": "Hello", "content": "World"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["title"] == "Hello"
    assert data["content"] == "World"
    assert data["author_name"] == user.name
    assert data["author_musician_id"] == str(musician.id)
    assert data["author_has_left"] is False
    assert data["id"] is not None
    assert data["created_at"] is not None
    assert data["attachments"] == []


@pytest.mark.parametrize(
    ("title", "content", "pushed"),
    [
        # A title is plain text, even when it reads like Markdown.
        ("1. Concert", "Hello", "1. Concert"),
        ("", "**Thursday**: [Lean on](/fanfare/t/partitions/1)", "Thursday: Lean on"),
    ],
)
@pytest.mark.asyncio
async def test_create_announcement_pushes_plain_text(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    held_at_once,
    title,
    content,
    pushed,
):
    """The push shows the title, else the content without its Markdown."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    with patch(
        "fanfaron.services.held_notifications.notify_announcement_created",
        new_callable=AsyncMock,
    ) as notify:
        response = await test_client.post(
            f"/api/fanfare/{fanfare.slug}/announcements",
            data={"title": title, "content": content},
        )

    assert response.status_code == 201
    assert notify.call_args.args[2:4] == (UUID(response.json()["id"]), pushed)


@pytest.mark.asyncio
async def test_create_announcement_refuses_an_unknown_form_field(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The refusal covers multipart too, not only JSON bodies.

    Worth its own test because a form body reaches the model through a
    different path than a JSON one, and the field names here are the ones the
    upload pages build by hand."""
    fanfare, _user, _musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"title": "Hello", "content": "World", "pinned": "true"},
    )

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "pinned"]


@pytest.mark.asyncio
async def test_create_announcement_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot post an announcement."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"title": "Hello", "content": "World"},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_create_announcement_no_title(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Title is optional — omitting it should succeed."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "Content only"},
    )
    assert response.status_code == 201
    data = response.json()
    assert data["title"] is None
    assert data["content"] == "Content only"


@pytest.mark.asyncio
async def test_list_announcements(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Members see the announcements of their band, with the author's name."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    a1 = AnnouncementFactory(
        fanfare_id=fanfare.id, author_id=musician.id, title="First"
    )
    a2 = AnnouncementFactory(
        fanfare_id=fanfare.id, author_id=musician.id, title="Second"
    )
    async_session.add_all([a1, a2])
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/announcements")
    assert response.status_code == 200
    data = response.json()["items"]
    assert len(data) == 2
    assert data[0]["author_name"] == user.name


@pytest.mark.asyncio
async def test_list_announcements_empty(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A band with no announcements returns an empty list."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/announcements")
    assert response.status_code == 200
    assert response.json()["items"] == []


@pytest.mark.asyncio
async def test_list_announcements_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Non-board members can read announcements."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    a = AnnouncementFactory(
        fanfare_id=fanfare.id, author_id=musician.id, title="Public"
    )
    async_session.add(a)
    await async_session.commit()

    response = await test_client.get(f"/api/fanfare/{fanfare.slug}/announcements")
    assert response.status_code == 200
    assert len(response.json()["items"]) == 1


@pytest.mark.asyncio
async def test_list_announcements_pagination(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Pagination returns pages with next_cursor."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    announcements = [
        AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id, title=f"A{i}")
        for i in range(25)
    ]
    async_session.add_all(announcements)
    await async_session.commit()

    # First page
    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/announcements?limit=20"
    )
    assert response.status_code == 200
    body = response.json()
    assert len(body["items"]) == 20
    assert body["next_cursor"] is not None

    # Second page
    response2 = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/announcements?limit=20&cursor={body['next_cursor']}"
    )
    assert response2.status_code == 200
    body2 = response2.json()
    assert len(body2["items"]) == 5
    assert body2["next_cursor"] is None


@pytest.mark.asyncio
async def test_list_announcements_invalid_cursor(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Invalid cursor returns 400."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client
    )

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/announcements?cursor=invalid"
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_get_announcement(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Get a single announcement by ID."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    a = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id, title="Solo")
    async_session.add(a)
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/announcements/{a.id}"
    )
    assert response.status_code == 200
    data = response.json()
    assert data["title"] == "Solo"
    assert data["author_name"] == user.name


@pytest.mark.asyncio
async def test_get_announcement_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Return 404 for non-existent announcement."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/announcements/{uuid4()}"
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_announcement(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can change the title of an announcement."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    a = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id, title="Old")
    async_session.add(a)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{a.id}",
        data={"title": "New", "content": "World"},
    )
    assert response.status_code == 200
    assert response.json()["title"] == "New"


@pytest.mark.asyncio
async def test_update_announcement_omitting_title_clears_it(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Editing is a full replace: omitting the title resets it to null."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    a = AnnouncementFactory(
        fanfare_id=fanfare.id,
        author_id=musician.id,
        title="Title",
        content="Old content",
    )
    async_session.add(a)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{a.id}",
        data={"content": "New content"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["title"] is None
    assert data["content"] == "New content"


@pytest.mark.asyncio
async def test_update_announcement_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Editing an unknown announcement returns 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{uuid4()}",
        data={"content": "X"},
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_update_announcement_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot edit an announcement."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    a = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    async_session.add(a)
    await async_session.commit()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{a.id}",
        data={"content": "X"},
    )
    assert response.status_code == 403


@pytest.mark.asyncio
async def test_delete_announcement(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """The board can delete an announcement."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    a = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    async_session.add(a)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/announcements/{a.id}"
    )
    assert response.status_code == 204


@pytest.mark.asyncio
async def test_delete_announcement_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Deleting an unknown announcement returns 404."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/announcements/{uuid4()}"
    )
    assert response.status_code == 404


@pytest.mark.asyncio
async def test_delete_announcement_non_board(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """A member outside the board cannot delete an announcement."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=False
    )

    a = AnnouncementFactory(fanfare_id=fanfare.id, author_id=musician.id)
    async_session.add(a)
    await async_session.commit()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/announcements/{a.id}"
    )
    assert response.status_code == 403


# --- Attachments ---


@pytest.mark.asyncio
async def test_create_announcement_with_attachments(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
    monkeypatch,
):
    """Images, PDF and audio attachments are saved and serialized."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "With files"},
        files=[
            ("files", ("poster.png", BytesIO(files.PNG), "image/png")),
            ("files", ("score.pdf", BytesIO(files.PDF), "application/pdf")),
            ("files", ("clip.mp3", BytesIO(files.MP3), "audio/mpeg")),
        ],
    )
    assert response.status_code == 201
    attachments = response.json()["attachments"]
    assert len(attachments) == 3
    # The PNG comes back as WebP: still images are re-encoded on the way in.
    assert {a["content_type"] for a in attachments} == {
        "image/webp",
        "application/pdf",
        "audio/mpeg",
    }
    for att in attachments:
        disk_name = att["filename"].removeprefix("/private-uploads/")
        assert (private_storage_dir / disk_name).exists()


@pytest.mark.asyncio
async def test_create_announcement_invalid_file_type(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An announcement with an executable file attached is refused."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "x"},
        files=[("files", ("virus.exe", BytesIO(b"bad"), "application/x-executable"))],
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_create_announcement_file_too_large(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis, monkeypatch
):
    """An attachment larger than the size limit is refused."""
    monkeypatch.setattr(settings, "max_attachment_size", 100)
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "x"},
        files=[("files", ("big.png", BytesIO(b"\x00" * 200), "image/png"))],
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_create_announcement_too_many_files(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """An announcement with more than ten attachments is refused."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    files = [
        ("files", (f"file{i}.png", BytesIO(b"\x00"), "image/png")) for i in range(11)
    ]
    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "x"},
        files=files,
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_update_announcement_add_attachment(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """Files sent with an edit are added to the attachments already there."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "c"},
        files=[("files", ("first.png", BytesIO(files.PNG), "image/png"))],
    )
    announcement_id = created.json()["id"]

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{announcement_id}",
        data={"content": "c"},
        files=[("files", ("second.pdf", BytesIO(files.PDF), "application/pdf"))],
    )
    assert response.status_code == 200
    assert len(response.json()["attachments"]) == 2


@pytest.mark.asyncio
async def test_update_announcement_remove_attachment(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
    monkeypatch,
):
    """Removing an attachment in an edit also deletes its file from storage."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "c"},
        files=[("files", ("shot.png", BytesIO(files.PNG), "image/png"))],
    )
    body = created.json()
    attachment = body["attachments"][0]
    disk_name = attachment["filename"].removeprefix("/private-uploads/")
    assert (private_storage_dir / disk_name).exists()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{body['id']}",
        data={"content": "c", "remove_attachment_ids": attachment["id"]},
    )
    assert response.status_code == 200
    assert response.json()["attachments"] == []
    assert not (private_storage_dir / disk_name).exists()


@pytest.mark.asyncio
async def test_update_announcement_too_many_attachments(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """An edit that brings the attachments past ten is refused."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "c"},
    )
    announcement_id = created.json()["id"]

    files = [
        ("files", (f"file{i}.png", BytesIO(b"\x00"), "image/png")) for i in range(11)
    ]
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{announcement_id}",
        data={"content": "c"},
        files=files,
    )
    assert response.status_code == 400


@pytest.mark.asyncio
async def test_delete_announcement_removes_attachment_files(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
    monkeypatch,
):
    """Deleting an announcement also deletes its attachment files from storage."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "c"},
        files=[("files", ("shot.png", BytesIO(files.PNG), "image/png"))],
    )
    body = created.json()
    disk_name = body["attachments"][0]["filename"].removeprefix("/private-uploads/")
    assert (private_storage_dir / disk_name).exists()

    response = await test_client.delete(
        f"/api/fanfare/{fanfare.slug}/announcements/{body['id']}"
    )
    assert response.status_code == 204
    assert not (private_storage_dir / disk_name).exists()


def _names(attachments) -> list[str]:
    return [a["original_name"] for a in attachments]


@pytest.mark.asyncio
async def test_create_announcement_attachments_keep_upload_order(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """Attachments keep the order in which they were uploaded."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "c"},
        files=[
            ("files", ("a.png", BytesIO(files.PNG), "image/png")),
            ("files", ("b.png", BytesIO(files.PNG), "image/png")),
            ("files", ("c.png", BytesIO(files.PNG), "image/png")),
        ],
    )
    assert response.status_code == 201
    attachments = response.json()["attachments"]
    assert _names(attachments) == ["a.png", "b.png", "c.png"]


@pytest.mark.asyncio
async def test_update_announcement_reorder_existing(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """An edit can reorder the attachments already there."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "c"},
        files=[
            ("files", ("a.png", BytesIO(files.PNG), "image/png")),
            ("files", ("b.png", BytesIO(files.PNG), "image/png")),
        ],
    )
    body = created.json()
    a_id = body["attachments"][0]["id"]
    b_id = body["attachments"][1]["id"]

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{body['id']}",
        data={"content": "c", "attachment_order": [b_id, a_id]},
    )
    assert response.status_code == 200
    assert _names(response.json()["attachments"]) == ["b.png", "a.png"]


@pytest.mark.asyncio
async def test_update_announcement_reorder_with_new_file(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """An edit can place a new file before an existing attachment."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "c"},
        files=[("files", ("a.png", BytesIO(files.PNG), "image/png"))],
    )
    body = created.json()
    a_id = body["attachments"][0]["id"]

    # New file placed before the existing one via the "new:0" token.
    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{body['id']}",
        data={"content": "c", "attachment_order": ["new:0", a_id]},
        files=[("files", ("b.png", BytesIO(files.PNG), "image/png"))],
    )
    assert response.status_code == 200
    assert _names(response.json()["attachments"]) == ["b.png", "a.png"]


@pytest.mark.asyncio
async def test_update_announcement_order_appends_unlisted(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """Without an explicit order, kept attachments come first, new files last."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "c"},
        files=[("files", ("a.png", BytesIO(files.PNG), "image/png"))],
    )
    body = created.json()

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{body['id']}",
        data={"content": "c"},
        files=[("files", ("b.png", BytesIO(files.PNG), "image/png"))],
    )
    assert response.status_code == 200
    assert _names(response.json()["attachments"]) == ["a.png", "b.png"]


@pytest.mark.asyncio
async def test_update_announcement_order_ignores_bad_tokens(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """Unknown or malformed entries in the attachment order are ignored."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "c"},
        files=[("files", ("a.png", BytesIO(files.PNG), "image/png"))],
    )
    body = created.json()
    a_id = body["attachments"][0]["id"]

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{body['id']}",
        data={
            "content": "c",
            "attachment_order": ["new:x", "new:9", str(uuid4()), "new:0", a_id],
        },
        files=[("files", ("b.png", BytesIO(files.PNG), "image/png"))],
    )
    assert response.status_code == 200
    assert _names(response.json()["attachments"]) == ["b.png", "a.png"]


@pytest.mark.asyncio
async def test_update_announcement_order_dedupes_tokens(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    storage_dir,
    monkeypatch,
):
    """An attachment listed twice in the order appears only once."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    created = await test_client.post(
        f"/api/fanfare/{fanfare.slug}/announcements",
        data={"content": "c"},
        files=[
            ("files", ("a.png", BytesIO(files.PNG), "image/png")),
            ("files", ("b.png", BytesIO(files.PNG), "image/png")),
        ],
    )
    body = created.json()
    a_id = body["attachments"][0]["id"]
    b_id = body["attachments"][1]["id"]

    response = await test_client.patch(
        f"/api/fanfare/{fanfare.slug}/announcements/{body['id']}",
        data={"content": "c", "attachment_order": [a_id, a_id, b_id]},
    )
    assert response.status_code == 200
    assert _names(response.json()["attachments"]) == ["a.png", "b.png"]


# --- Neighbor lookup (around_id / direction) ---


@pytest.mark.asyncio
async def test_list_announcements_around_id_older(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Get announcements older than the reference."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    now = datetime.now(UTC)
    a1 = AnnouncementFactory(
        fanfare_id=fanfare.id,
        author_id=musician.id,
        title="Old",
        created_at=now - timedelta(hours=3),
    )
    a2 = AnnouncementFactory(
        fanfare_id=fanfare.id,
        author_id=musician.id,
        title="Middle",
        created_at=now - timedelta(hours=2),
    )
    a3 = AnnouncementFactory(
        fanfare_id=fanfare.id,
        author_id=musician.id,
        title="New",
        created_at=now - timedelta(hours=1),
    )
    async_session.add_all([a1, a2, a3])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/announcements?around_id={a2.id}&direction=older&limit=10"
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["title"] == "Old"


@pytest.mark.asyncio
async def test_list_announcements_around_id_newer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Get announcements newer than the reference."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    now = datetime.now(UTC)
    a1 = AnnouncementFactory(
        fanfare_id=fanfare.id,
        author_id=musician.id,
        title="Old",
        created_at=now - timedelta(hours=3),
    )
    a2 = AnnouncementFactory(
        fanfare_id=fanfare.id,
        author_id=musician.id,
        title="Middle",
        created_at=now - timedelta(hours=2),
    )
    a3 = AnnouncementFactory(
        fanfare_id=fanfare.id,
        author_id=musician.id,
        title="New",
        created_at=now - timedelta(hours=1),
    )
    async_session.add_all([a1, a2, a3])
    await async_session.commit()

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/announcements?around_id={a2.id}&direction=newer&limit=10"
    )
    assert response.status_code == 200
    items = response.json()["items"]
    assert len(items) == 1
    assert items[0]["title"] == "New"


@pytest.mark.asyncio
async def test_list_announcements_around_id_not_found(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Return empty list when around_id doesn't exist."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    response = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/announcements?around_id={uuid4()}&direction=older"
    )
    assert response.status_code == 200
    assert response.json()["items"] == []


@pytest.mark.asyncio
async def test_list_announcements_cursor_newer(
    test_client: AsyncClient, async_session: AsyncSession, fake_redis
):
    """Cursor pagination with direction=newer."""
    fanfare, user, musician = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )

    now = datetime.now(UTC)
    announcements = [
        AnnouncementFactory(
            fanfare_id=fanfare.id,
            author_id=musician.id,
            title=f"A{i}",
            created_at=now + timedelta(hours=i),
        )
        for i in range(5)
    ]
    async_session.add_all(announcements)
    await async_session.commit()

    # Page 1 (newest first): A4, A3 → cursor at A3
    resp1 = await test_client.get(f"/api/fanfare/{fanfare.slug}/announcements?limit=2")
    cursor1 = resp1.json()["next_cursor"]
    assert cursor1 is not None

    # Page 2: A2, A1 → cursor at A1
    resp2 = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/announcements?limit=2&cursor={cursor1}"
    )
    cursor2 = resp2.json()["next_cursor"]
    assert cursor2 is not None

    # Go back newer from A1's cursor: should get items newer than A1 (A2, A3, A4)
    resp3 = await test_client.get(
        f"/api/fanfare/{fanfare.slug}/announcements?cursor={cursor2}&direction=newer&limit=10"
    )
    assert resp3.status_code == 200
    items = resp3.json()["items"]
    assert len(items) == 3
    # Results should be in newest-first order (reversed from ASC)
    assert items[0]["title"] == "A4"
    assert items[2]["title"] == "A2"


# --- Model __str__ coverage ---


def test_announcement_str():
    """The title."""
    a = Announcement(
        id=uuid7(), title="Test", content="x", fanfare_id=uuid7(), author_id=uuid7()
    )
    assert str(a) == "Test"


def test_announcement_str_no_title():
    """Without a title, the start of the text."""
    a = Announcement(id=uuid7(), content="x", fanfare_id=uuid7(), author_id=uuid7())
    assert str(a) == "x"


def test_announcement_attachment_str():
    """An attachment reads as its original file name."""
    att = AnnouncementAttachment(
        id=uuid7(),
        announcement_id=uuid7(),
        filename="announcement-x.png",
        original_name="poster.png",
        content_type="image/png",
    )
    assert str(att) == "poster.png"


def test_event_organizer_str():
    """The organizing musician."""
    musician_id = uuid7()
    ec = EventOrganizer(event_id=uuid7(), musician_id=musician_id)
    assert str(ec) == str(musician_id)


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["edit", "delete"])
async def test_a_failed_commit_keeps_the_announcement_files(
    test_client: AsyncClient,
    async_session: AsyncSession,
    fake_redis,
    private_storage_dir,
    failing_commit,
    change: str,
):
    """Files removed with an announcement stay when the change is not saved."""
    fanfare, _, _ = await _setup_member(
        async_session, fake_redis, test_client, is_board=True
    )
    body = (
        await test_client.post(
            f"/api/fanfare/{fanfare.slug}/announcements",
            data={"content": "c"},
            files=[("files", ("shot.png", BytesIO(files.PNG), "image/png"))],
        )
    ).json()
    before = files.stored(private_storage_dir)
    url = f"/api/fanfare/{fanfare.slug}/announcements/{body['id']}"
    failing_commit()

    with pytest.raises(RuntimeError):
        if change == "edit":
            await test_client.patch(
                url,
                data={
                    "content": "c",
                    "remove_attachment_ids": body["attachments"][0]["id"],
                },
            )
        else:
            await test_client.delete(url)

    assert files.stored(private_storage_dir) == before
