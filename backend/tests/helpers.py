"""Helpers the API tests share."""

from httpx2 import AsyncClient, Response
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import SQLModel

from fanfaron.models import Fanfare, Musician, MusicianRole, User
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import FanfareFactory, MusicianFactory, UserFactory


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


def person_columns() -> set[str]:
    """Every column that points at a user or a musician, as "table.column"."""
    return {
        f"{table.name}.{column.name}"
        for table in SQLModel.metadata.sorted_tables
        for column in table.columns
        for key in column.foreign_keys
        if key.column.table.name in ("user", "musician")
    }
