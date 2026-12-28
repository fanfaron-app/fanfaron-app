"""Helpers the API tests share."""

from httpx2 import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.models import Fanfare, Musician, MusicianRole, User
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import FanfareFactory, MusicianFactory, UserFactory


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
