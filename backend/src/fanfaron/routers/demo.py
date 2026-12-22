"""The account's demo band: open it, start it over, leave it, and turn its
second band on or off."""

from datetime import UTC, datetime

from fastapi import APIRouter, status
from redis.asyncio import Redis
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import Fanfare, Musician, User
from fanfaron.routers.dependencies import DbSession, IdentifiedUser, RedisConn
from fanfaron.schemas import DocModel
from fanfaron.services.deletion import purge_fanfare
from fanfaron.services.demo import (
    build_demo,
    build_second_demo,
    demo_of,
    second_demo_of,
)
from fanfaron.services.rate_limit import check_demo_build_quota
from fanfaron.services.roster import has_band_access
from fanfaron.tasks import schedule_thumbnail

router = APIRouter(prefix="/api/demo", tags=["demo"])


class DemoResponse(DocModel):
    """The account's demo band."""

    slug: str


async def _build(
    session: AsyncSession, user: User, *, second: bool = False
) -> DemoResponse:
    """Build the account's demo band, and its second band if asked, and commit
    them."""
    now = datetime.now(UTC)
    demo = await build_demo(session, user, now)
    files = demo.files
    try:
        if second:
            built = await build_second_demo(session, demo.fanfare, user, now)
            files.others.append(built.files)

        await session.commit()
    except Exception:
        await files.delete()
        raise

    for name in demo.files.private:
        schedule_thumbnail(name, "application/pdf")

    return DemoResponse(slug=demo.fanfare.slug)


async def _count_build(redis: Redis, user: User) -> None:
    """Count one build against the daily cap, or refuse it. Called before the
    current demo is deleted, so a refused build leaves it in place."""
    retry_after = await check_demo_build_quota(redis, user.id)
    if retry_after is not None:
        raise ApiError(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code=ErrorCode.TOO_MANY_REQUESTS,
            detail="Too many requests",
            headers={"Retry-After": str(retry_after)},
        )


async def _build_once(
    session: AsyncSession, user: User, *, second: bool = False
) -> DemoResponse:
    """Build the account's demo band. A request that races another one for the
    same account gets the band the other built."""
    try:
        return await _build(session, user, second=second)
    except IntegrityError:
        await session.rollback()
        # The rollback expired the account, which async code cannot reload
        # on access.
        await session.refresh(user)

    built = await demo_of(session, user.id)
    if built is not None:
        return DemoResponse(slug=built.slug)

    # A made-up phone number another demo took meanwhile: once more.
    return await _build(session, user, second=second)


async def _owner_is_in(session: AsyncSession, demo: Fanfare, user: User) -> bool:
    """Whether the owner can still open their demo band: they did not leave it
    through the band's own pages."""
    result = await session.execute(
        select(Musician).where(
            col(Musician.fanfare_id) == demo.id, col(Musician.user_id) == user.id
        )
    )
    musician = result.scalar_one_or_none()
    return musician is not None and has_band_access(musician)


@router.post(
    "",
    summary="Open the demo band",
    responses={
        401: {"description": "Not authenticated"},
        429: {"description": "Built too often today"},
    },
)
async def open_demo(
    user: IdentifiedUser, session: DbSession, redis: RedisConn
) -> DemoResponse:
    """Return the account's demo band, building it the first time, or again
    if the owner left it."""
    existing = await demo_of(session, user.id)
    if existing is not None and await _owner_is_in(session, existing, user):
        return DemoResponse(slug=existing.slug)

    await _count_build(redis, user)
    if existing is not None:
        await purge_fanfare(session, existing)

    return await _build_once(session, user)


@router.post(
    "/reset",
    summary="Start the demo band over",
    responses={
        401: {"description": "Not authenticated"},
        429: {"description": "Built too often today"},
    },
)
async def reset_demo(
    user: IdentifiedUser, session: DbSession, redis: RedisConn
) -> DemoResponse:
    """Replace the account's demo band with a new one, as on the first day.
    A demo with a second band gets a new second band too."""
    await _count_build(redis, user)
    existing = await demo_of(session, user.id)
    second = False
    if existing is not None:
        second = await second_demo_of(session, existing) is not None
        await purge_fanfare(session, existing)

    return await _build_once(session, user, second=second)


@router.delete(
    "",
    summary="Leave the demo band",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"description": "Not authenticated"}},
)
async def leave_demo(user: IdentifiedUser, session: DbSession) -> None:
    """Delete the account's demo band, with everything done in it, and its
    second band."""
    existing = await demo_of(session, user.id)
    if existing is not None:
        await purge_fanfare(session, existing)


async def _open_demo_of(session: AsyncSession, user: User) -> Fanfare:
    """The account's demo band, which the owner did not leave, or 404."""
    demo = await demo_of(session, user.id)
    if demo is None or not await _owner_is_in(session, demo, user):
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.NOT_FOUND,
            detail="No demo band",
        )

    return demo


@router.post(
    "/second",
    summary="Add the second demo band",
    responses={
        401: {"description": "Not authenticated"},
        404: {"description": "No demo band"},
        429: {"description": "Built too often today"},
    },
)
async def add_second_demo(
    user: IdentifiedUser, session: DbSession, redis: RedisConn
) -> DemoResponse:
    """Add a second band to the account's demo band, whose events clash with
    the demo's. Returns the second band, the one already there if any."""
    demo = await _open_demo_of(session, user)
    existing = await second_demo_of(session, demo)
    if existing is not None and await _owner_is_in(session, existing, user):
        return DemoResponse(slug=existing.slug)

    await _count_build(redis, user)
    if existing is not None:
        # The owner left it through its own pages: a new one replaces it.
        await purge_fanfare(session, existing)

    try:
        second = await build_second_demo(session, demo, user, datetime.now(UTC))
        try:
            await session.commit()
        except Exception:
            await second.files.delete()
            raise
    except IntegrityError:
        # Another request for the same account added it first.
        await session.rollback()
        await session.refresh(demo)
        built = await second_demo_of(session, demo)
        if built is None:
            raise

        return DemoResponse(slug=built.slug)

    return DemoResponse(slug=second.fanfare.slug)


@router.delete(
    "/second",
    summary="Delete the second demo band",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"description": "Not authenticated"}},
)
async def delete_second_demo(user: IdentifiedUser, session: DbSession) -> None:
    """Delete the second band of the account's demo band, keeping the demo."""
    demo = await demo_of(session, user.id)
    second = await second_demo_of(session, demo) if demo is not None else None
    if second is not None:
        await purge_fanfare(session, second)
