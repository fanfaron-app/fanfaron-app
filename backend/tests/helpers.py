"""Helpers the API tests share."""

import io
import zipfile

from httpx2 import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel

from fanfaron.models import Fanfare, Musician, MusicianRole, User
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import FanfareFactory, MusicianFactory, UserFactory
from tests.routes import api_routes


def assert_refused(
    response: Response, status: int, code: str, detail: str | None = None
) -> None:
    """Check that the API refused the request with this status and error code.
    Not a member and not on the board share the code "forbidden": pass the
    detail to tell them apart."""
    assert response.status_code == status, response.text
    body = response.json()
    assert body["code"] == code, body
    if detail is not None:
        assert body["detail"] == detail, body


async def setup_member(
    session: AsyncSession, fake_redis, client: AsyncClient, *, is_board: bool
) -> tuple[Fanfare, User, Musician]:
    """Create a band with one active musician, and sign them in on the client."""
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

    client.cookies.set(SESSION_COOKIE, await create_session(fake_redis, user.id))
    return fanfare, user, musician


def readable(response) -> str:
    """The text of a response, a spreadsheet's included."""
    if not response.content.startswith(b"PK"):
        return response.text

    with zipfile.ZipFile(io.BytesIO(response.content)) as archive:
        return "".join(archive.read(name).decode() for name in archive.namelist())


def read_urls(fanfare, user, musician, gig) -> list[str]:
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
            f"{url}?status=PENDING,CONFIRMED,CANCELLED,DELETED,DRAFT&filter=all"
            for url in lists
        ),
    ]


def person_columns() -> set[str]:
    """Every column that points at a user or a musician, as "table.column"."""
    return {
        f"{table.name}.{column.name}"
        for table in SQLModel.metadata.sorted_tables
        for column in table.columns
        for key in column.foreign_keys
        if key.column.table.name in ("user", "musician")
    }
