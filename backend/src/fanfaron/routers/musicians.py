from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy import func
from sqlalchemy.orm import selectinload
from sqlmodel import col, select

from fanfaron.database import get_or_404
from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import (
    Fanfare,
    HeldTopic,
    Musician,
    MusicianRole,
    User,
    feature_available,
)
from fanfaron.routers.dependencies import (
    BandFanfare,
    BandMusician,
    CurrentUser,
    DbSession,
    RequestModel,
    SuccessResponse,
    allowed_when_read_only,
    require_board,
)
from fanfaron.routers.musician_schemas import (
    MusicianResponse,
    serialize_invitation,
    serialize_musician,
)
from fanfaron.services.activity import (
    record_member_left,
)
from fanfaron.services.billing import pays_for
from fanfaron.services.departure import drop_upcoming_answers, recheck_line_ups
from fanfaron.services.held_notifications import BY_BOARD, BY_SELF, hold
from fanfaron.services.instruments import check_line_up_instrument
from fanfaron.services.invitations import (
    invite_to_board,
    lapsed_band_invitations,
    pending_band_invitations,
    pending_board_invitations,
    withdraw_board_invitation,
)
from fanfaron.services.playability import events_on_main_instrument
from fanfaron.services.roster import (
    board_clauses,
    has_band_access,
    on_roster_clauses,
)
from fanfaron.services.visibility import (
    display_name,
    visible_name,
)
from fanfaron.tasks import schedule_held, send_musician_left

router = APIRouter(prefix="/api/fanfare/{slug}", tags=["musicians"])


# --- Request / Response models ---


class MusicianUpdateRequest(RequestModel):
    role: MusicianRole | None = None
    """Member, board or guest — the three are exclusive. Board, for someone
    not on it, invites them: they join once they accept. A guest loses the
    invitation they had."""

    primary_instrument_id: UUID | None = None
    """Primary instrument ID."""


class SelfUpdateRequest(RequestModel):
    primary_instrument_id: UUID | None = None
    """Primary instrument ID."""

    # Spelled out as the two roles a musician may give themselves rather than
    # "anything but BOARD", so a future privileged role has to opt in
    # deliberately instead of being self-service by omission.
    role: Literal[MusicianRole.MEMBER, MusicianRole.GUEST] | None = None
    """Own place on the line-up: step off as a guest, or come back onto it.
    The board seat is not among them — only the board hands it out."""

    share_email: bool | None = None
    """Whether to share your email with non-board members of this fanfare."""

    share_phone: bool | None = None
    """Whether to share your phone with non-board members of this fanfare."""


# --- Helpers ---


async def _guard_line_up_change(
    session: DbSession,
    fanfare_id: UUID,
    musician: Musician,
    new_role: MusicianRole,
) -> None:
    """Refuse a role change that would leave the band without a line-up or
    without a board. Shared by the self-service and the board routes: the two
    used to guard on their own and drifted, which let the sole board member
    step down through the self-service one."""
    if new_role == musician.role:
        return

    roster = list(
        (
            await session.execute(
                select(Musician).where(
                    Musician.fanfare_id == fanfare_id,
                    *on_roster_clauses(),
                )
            )
        )
        .scalars()
        .all()
    )

    if new_role == MusicianRole.GUEST and len(roster) <= 1:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.LAST_MUSICIAN_GUEST,
            detail="Cannot become a guest as the last musician",
        )

    # Any move out of BOARD gives up the seat — handing it over or stepping off
    # the line-up — so one guard covers them all.
    if musician.is_board and len([m for m in roster if m.is_board]) <= 1:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.LAST_BOARD_MEMBER,
            detail="Cannot remove the last board member",
        )

    if new_role != MusicianRole.BOARD:
        await _guard_payer(session, fanfare_id, musician)


async def _guard_payer(
    session: DbSession, fanfare_id: UUID, musician: Musician
) -> None:
    """Refuse to take the person who pays the subscription off the board:
    another board member takes over the payment first."""
    if musician.user_id is None or not musician.is_board:
        return

    if await pays_for(session, fanfare_id, musician.user_id):
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.PAYER_ON_BOARD,
            detail="The person who pays stays on the board",
        )


# --- Endpoints ---


@router.post(
    "/leave",
    summary="Leave the band",
    responses={
        400: {"description": "Cannot leave"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not an active musician"},
    },
)
@allowed_when_read_only
async def leave_band(
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> SuccessResponse:
    """Leave the band. Sets left_at and removes board status."""
    active_filter = (Musician.fanfare_id == fanfare.id, *on_roster_clauses())

    if musician.is_board:
        board_result = await session.execute(
            select(Musician).where(
                Musician.fanfare_id == fanfare.id,
                *board_clauses(),
            )
        )
        if len(board_result.scalars().all()) <= 1:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.LAST_BOARD_MEMBER_LEAVE,
                detail="Cannot leave as the last board member",
            )

    await _guard_payer(session, fanfare.id, musician)
    member_result = await session.execute(select(Musician).where(*active_filter))
    if len(member_result.scalars().all()) <= 1:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.LAST_MUSICIAN_LEAVE,
            detail="Cannot leave as the last musician",
        )

    musician.left_at = datetime.now(UTC)
    musician.role = MusicianRole.MEMBER
    session.add(musician)
    await withdraw_board_invitation(session, musician)
    dropped = await drop_upcoming_answers(session, [musician.id], musician.left_at)
    record_member_left(
        session,
        fanfare_id=fanfare.id,
        musician_id=musician.id,
        actor_id=user.id,
    )
    await session.commit()
    if feature_available(fanfare, "playability"):
        recheck_line_ups(dropped)

    await send_musician_left(fanfare.id, display_name(user), user.id)

    return SuccessResponse(success=True)


@router.get(
    "/musicians",
    summary="List musicians",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a musician"},
    },
)
async def list_musicians(
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
    expired: bool = False,
) -> list[MusicianResponse]:
    """List musicians. Board sees all, the pending invitations last; members see
    the line-up plus the guests, who have to be reachable — calling one in is
    done outside the app.

    With `expired`, the board gets only the invitations that lapsed lately,
    and anyone else an empty list. An app that does not know these rows would
    take them for members, so they never come with the roster."""
    if expired:
        if not musician.is_board:
            return []

        lapsed = await lapsed_band_invitations(session, fanfare.id)
        return [serialize_invitation(i, expired=True) for i in lapsed]

    stmt = (
        select(Musician)
        .join(User, col(Musician.user_id) == col(User.id))
        .where(Musician.fanfare_id == fanfare.id)
        .options(
            selectinload(Musician.user),
            selectinload(Musician.primary_instrument),
        )
        .order_by(func.unaccent(User.name))
    )
    result = await session.execute(stmt)
    musicians = result.scalars().all()

    if musician.is_board:
        invitations = await pending_band_invitations(session, fanfare.id)
        to_board = await pending_board_invitations(session, fanfare.id)
        return [
            serialize_musician(
                m,
                viewer_is_board=True,
                viewer_user_id=user.id,
                board_invitation=to_board.get(m.id),
            )
            for m in musicians
        ] + [serialize_invitation(i) for i in invitations]

    return [
        serialize_musician(m, viewer_is_board=False, viewer_user_id=user.id)
        for m in musicians
        if has_band_access(m)
    ]


async def _recheck_instrument_change(
    session: DbSession,
    fanfare: Fanfare,
    musician: Musician,
    old_instrument: UUID | None,
) -> None:
    """Check again the line-ups a new main instrument changed, as after an
    answer, so a desk that falls short or fills up is announced."""
    if musician.primary_instrument_id == old_instrument:
        return

    if not feature_available(fanfare, "playability"):
        return

    recheck_line_ups(await events_on_main_instrument(session, musician.id))


@router.patch(
    "/musicians/me",
    summary="Update own instrument",
    responses={
        400: {"description": "Invalid instrument"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not an active musician"},
    },
)
@allowed_when_read_only
async def update_own_musician(
    body: SelfUpdateRequest,
    fanfare: BandFanfare,
    musician: BandMusician,
    user: CurrentUser,
    session: DbSession,
) -> MusicianResponse:
    """Update the authenticated member's instrument in a fanfare."""
    update_data = body.model_dump(exclude_unset=True)

    await check_line_up_instrument(
        session, fanfare.id, update_data.get("primary_instrument_id")
    )

    # Changing one's own place on the line-up leaves the same holes as leaving
    # the band, so it takes the same guards.
    old_role = musician.role
    await _guard_line_up_change(
        session, fanfare.id, musician, update_data.get("role", old_role)
    )

    old_instrument = musician.primary_instrument_id
    for field, value in update_data.items():
        setattr(musician, field, value)

    if musician.role == MusicianRole.GUEST:
        await withdraw_board_invitation(session, musician)

    # The board owns the line-up, so it hears about a member stepping off it —
    # and about them coming back, or its picture would stay stale. It hears
    # once the edits settle, and only if the role changed by then.
    held_role = None
    if musician.role != old_role:
        held_role = await hold(
            session,
            HeldTopic.MEMBER_ROLE,
            musician.id,
            user.id,
            before=old_role,
            detail=BY_SELF,
        )

    session.add(musician)
    await session.commit()
    await _recheck_instrument_change(session, fanfare, musician, old_instrument)
    await session.refresh(musician, attribute_names=["user", "primary_instrument"])
    if held_role is not None:
        await schedule_held(HeldTopic.MEMBER_ROLE, musician.id, held_role)

    return serialize_musician(
        musician, viewer_is_board=musician.is_board, viewer_user_id=user.id
    )


@router.delete(
    "/musicians/{musician_id}",
    summary="Remove a musician from the band (board only)",
    responses={
        400: {"description": "Invalid target"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Musician not found"},
    },
    dependencies=[Depends(require_board)],
)
@allowed_when_read_only
async def remove_musician(
    musician_id: UUID,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> SuccessResponse:
    """Take a musician off the band. Board only.

    There was no way to do this: `left_at` was only ever written by someone
    about themselves, and the best a board could manage was `role: GUEST` —
    a guest still reads everything the band has. Sets `left_at` rather than
    deleting the row, the person's answers and reimbursements pointing at it.
    """
    target = await get_or_404(
        session,
        select(Musician).where(
            Musician.id == musician_id,
            Musician.fanfare_id == fanfare.id,
        ),
        "Musician",
    )

    if target.left_at is not None:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.MUSICIAN_ALREADY_LEFT,
            detail="Musician has already left",
        )

    # This refusal is also what keeps the band from losing its board and from
    # emptying: the caller is a board member and stays one, so removing anybody
    # else leaves at least them. Counting the board or the roster on top, the way
    # `leave` has to, would be dead code here — and counting the roster would
    # refuse to remove a guest from a band whose line-up is down to the caller,
    # a guest not being part of it.
    if target.user_id == user.id:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.USE_LEAVE_INSTEAD,
            detail="Use leave to step off the band yourself",
        )

    await _guard_payer(session, fanfare.id, target)
    target.left_at = datetime.now(UTC)
    target.role = MusicianRole.MEMBER
    session.add(target)
    await withdraw_board_invitation(session, target)
    dropped = await drop_upcoming_answers(session, [target.id], target.left_at)
    record_member_left(
        session,
        fanfare_id=fanfare.id,
        musician_id=target.id,
        actor_id=user.id,
    )
    await session.commit()
    if feature_available(fanfare, "playability"):
        recheck_line_ups(dropped)

    await session.refresh(target, attribute_names=["user"])
    await send_musician_left(fanfare.id, visible_name(target), user.id)

    return SuccessResponse(success=True)


@router.patch(
    "/musicians/{musician_id}",
    summary="Update a musician",
    responses={
        400: {"description": "Invalid update"},
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
        404: {"description": "Musician not found"},
    },
    dependencies=[Depends(require_board)],
)
@allowed_when_read_only
async def update_musician(
    musician_id: UUID,
    body: MusicianUpdateRequest,
    fanfare: BandFanfare,
    user: CurrentUser,
    session: DbSession,
) -> MusicianResponse:
    """Update a musician's role or instrument.

    Board, for a musician not on it, invites them onto it instead: their role
    stays until they accept, and the answer shows the invitation. In a demo
    band, whose musicians are made up, the seat is given at once. A musician
    who becomes a guest loses the invitation they had.
    """
    target = await get_or_404(
        session,
        select(Musician)
        .where(Musician.id == musician_id, Musician.fanfare_id == fanfare.id)
        .options(
            selectinload(Musician.user),
            selectinload(Musician.primary_instrument),
        ),
        "Musician",
    )

    update_data = body.model_dump(exclude_unset=True)
    old_role = target.role

    invite_onto_board = (
        update_data.get("role") == MusicianRole.BOARD
        and not target.is_board
        and not fanfare.is_demo
    )
    if invite_onto_board:
        if target.left_at is not None:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.MUSICIAN_ALREADY_LEFT,
                detail="Musician has already left",
            )

        del update_data["role"]

    await _guard_line_up_change(
        session, fanfare.id, target, update_data.get("role", old_role)
    )

    await check_line_up_instrument(
        session, fanfare.id, update_data.get("primary_instrument_id")
    )

    old_instrument = target.primary_instrument_id
    for field, value in update_data.items():
        setattr(target, field, value)

    held_invitation = None
    if invite_onto_board:
        invitation, invited = await invite_to_board(session, target, user)
        if invited:
            held_invitation = (
                invitation.id,
                await hold(session, HeldTopic.BOARD_INVITATION, invitation.id, user.id),
            )
    elif target.role == MusicianRole.GUEST:
        await withdraw_board_invitation(session, target)

    # One field, one notification: a single move covers what used to be
    # promotion, demotion and status change. It goes out once the edits
    # settle, and only if the role changed by then: a wrong pick put right at
    # once reaches nobody, and leaves nothing in the feed.
    held_role = None
    if target.role != old_role:
        held_role = await hold(
            session,
            HeldTopic.MEMBER_ROLE,
            target.id,
            user.id,
            before=old_role,
            detail=BY_BOARD,
        )

    session.add(target)
    await session.commit()
    await _recheck_instrument_change(session, fanfare, target, old_instrument)
    await session.refresh(target, attribute_names=["user", "primary_instrument"])
    if held_role is not None:
        await schedule_held(HeldTopic.MEMBER_ROLE, target.id, held_role)

    if held_invitation is not None:
        await schedule_held(HeldTopic.BOARD_INVITATION, *held_invitation)

    to_board = await pending_board_invitations(session, fanfare.id, target.id)
    return serialize_musician(
        target,
        viewer_is_board=True,
        viewer_user_id=user.id,
        board_invitation=to_board.get(target.id),
    )
