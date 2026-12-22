import json
import secrets
from datetime import UTC, datetime
from typing import Literal

from fastapi import APIRouter, Depends, Request, Response, UploadFile, status
from fastapi.responses import JSONResponse
from pydantic import Field
from sqlmodel import select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.i18n import Locale, TimeZoneName
from fanfaron.models import Diet, GarmentCut, GarmentSize, OTPPurpose, User
from fanfaron.routers.auth import perform_otp_send
from fanfaron.routers.dependencies import (
    ClientIP,
    CurrentUser,
    DbSession,
    RedisConn,
    RequestModel,
    defer_follow_ups,
)
from fanfaron.schemas import DocModel
from fanfaron.services import filetype, images
from fanfaron.services.account import close_account, sole_board_bands
from fanfaron.services.deletion import BandFiles
from fanfaron.services.export import build_export
from fanfaron.services.identifier import NormalizedIdentifier
from fanfaron.services.merge import merge_users
from fanfaron.services.moderation import remove_avatar
from fanfaron.services.otp import consume_otp, find_valid_otp, has_pending_otp
from fanfaron.services.rate_limit import (
    check_export_quota,
    check_otp_verify,
    record_otp_verify_failure,
    reset_otp_limits,
)
from fanfaron.services.session import clear_session_cookie
from fanfaron.services.storage import avatar_url as _avatar_url
from fanfaron.services.storage import public_files

router = APIRouter(prefix="/api/auth/profile", tags=["profile"])

ALLOWED_AVATAR_TYPES = {"image/jpeg", "image/png", "image/webp"}
MAX_AVATAR_SIZE = 2 * 1024 * 1024  # 2 MB


# --- Request / Response models ---


class ProfileUpdateRequest(RequestModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    """Display name."""

    # Null is a value here, not an absence: it is how somebody takes back what
    # they said. `exclude_unset` in the handler is what tells the two apart, so
    # a field left out of the body is untouched while one sent as null is
    # cleared.
    garment_cut: GarmentCut | None = None
    """Cut of band garment, or null for "I would rather not say"."""

    garment_size: GarmentSize | None = None
    """Size of band garment, or null."""

    diet: Diet | None = None
    """What they eat, or null."""

    locale: Locale | None = None
    """Language the app is read in, used for the notifications sent to them."""

    timezone: TimeZoneName | None = None
    """IANA time zone the app is read in, used for the dates in the
    notifications sent to them."""


class ProfileResponse(DocModel):
    id: str
    """User ID."""

    name: str
    """Display name."""

    email: str | None
    """Email address."""

    phone: str | None
    """Phone number."""

    avatar: str | None
    """Avatar URL."""

    garment_cut: GarmentCut | None
    """Cut of band garment, or null where they did not say."""

    garment_size: GarmentSize | None
    """Size of band garment, or null."""

    diet: Diet | None
    """What they eat, or null."""

    locale: str | None
    """Language the app is read in, or null until the app reports it."""

    timezone: str | None
    """Time zone the app is read in, or null until the app reports it."""


class AvatarResponse(DocModel):
    """Where the freshly stored avatar can be read from."""

    avatar: str | None


class IdentityOTPSentResponse(DocModel):
    """Confirmation that a code went out, without repeating the identity back."""

    sent_to: str
    """Masked destination, so a caller can tell the user where to look without
    the response being able to confirm an address to whoever intercepts it."""

    retry_after: int
    """Seconds before another code may be asked for."""


class DeletionBlockersResponse(DocModel):
    """What stands between the account and being closed."""

    bands: list[str]
    """Bands where they are the only board member: closing would leave those
    bands with nobody able to run them."""


class IdentityRequest(RequestModel):
    identifier: NormalizedIdentifier
    """Email address or phone number to add."""


class IdentityVerifyRequest(RequestModel):
    identifier: NormalizedIdentifier
    """Email address or phone number to verify."""

    code: str = Field(min_length=6, max_length=6)
    """6-digit OTP code."""

    force: bool = False
    """Force merge even if it causes identity loss."""


class IdentityDeleteRequest(RequestModel):
    type: Literal["email", "phone"]
    """Which identity to remove."""


class MergeConflictResponse(DocModel):
    detail: str
    """Error type identifier."""

    lost_identity: dict[str, str]
    """The identity that would be lost."""


# --- Helpers ---


def _profile_response(user: User) -> ProfileResponse:
    """The account as its owner reads it back after a change."""
    return ProfileResponse(
        id=str(user.id),
        name=user.name,
        email=user.email,
        phone=user.phone,
        avatar=_avatar_url(user.avatar),
        garment_cut=user.garment_cut,
        garment_size=user.garment_size,
        diet=user.diet,
        locale=user.locale,
        timezone=user.timezone,
    )


# --- Endpoints ---


@router.patch(
    "",
    summary="Update profile",
    responses={401: {"description": "Not authenticated"}},
)
async def update_profile(
    body: ProfileUpdateRequest,
    user: CurrentUser,
    session: DbSession,
) -> ProfileResponse:
    """Update the authenticated user's profile."""
    update_data = body.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        setattr(user, field, value)

    session.add(user)
    await session.commit()
    await session.refresh(user)

    return _profile_response(user)


@router.post(
    "/avatar",
    summary="Upload avatar",
    responses={
        400: {"description": "Invalid file"},
        401: {"description": "Not authenticated"},
    },
)
async def upload_avatar(
    file: UploadFile,
    user: CurrentUser,
    session: DbSession,
) -> AvatarResponse:
    """Upload or replace the user avatar.

    Signing up is self-service, so this is the one upload anyone on the internet
    can reach — which is why what it stores is decided by the bytes alone.
    """
    content = await file.read()
    if len(content) > MAX_AVATAR_SIZE:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.IMAGE_TOO_LARGE,
            detail="File must be under 2 MB",
            params={"max_mb": MAX_AVATAR_SIZE // (1024 * 1024)},
        )

    content_type = filetype.sniff(content)
    if content_type not in ALLOWED_AVATAR_TYPES:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.IMAGE_TYPE_NOT_ALLOWED,
            detail="File must be JPEG, PNG, or WebP",
        )

    content, content_type = await images.downscale(
        content, content_type, images.AVATAR_MAX_EDGE
    )
    ext = filetype.extension_for(content_type)
    filename = f"avatar-{user.id}-{secrets.token_hex(4)}{ext}"

    previous = user.avatar
    user.avatar = await public_files.save(content, filename)
    session.add(user)
    await session.commit()
    if previous:
        await public_files.delete(previous)

    return AvatarResponse(avatar=_avatar_url(user.avatar))


@router.delete(
    "/avatar",
    summary="Delete avatar",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={401: {"description": "Not authenticated"}},
)
async def delete_avatar(
    user: CurrentUser,
    session: DbSession,
) -> None:
    """Delete the user avatar."""
    await remove_avatar(session, user)


# --- Identity management ---


@router.post(
    "/identity",
    summary="Send OTP for identity change",
    responses={
        400: {"description": "Identity already owned"},
        401: {"description": "Not authenticated"},
        500: {"description": "Failed to send OTP"},
    },
)
async def request_identity_otp(
    body: IdentityRequest,
    user: CurrentUser,
    request: Request,
    session: DbSession,
    redis: RedisConn,
) -> IdentityOTPSentResponse:
    """Send an OTP to a new or replacement identity.

    Goes through the same guarded pipeline as login, so the SMS kill-switch,
    region/mobile filter and anti-pumping limits apply here too. The code is
    minted for this purpose alone and a login code will not stand in for it.
    """
    identifier = body.identifier
    is_email = "@" in identifier

    if (is_email and user.email == identifier) or (
        not is_email and user.phone == identifier
    ):
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.IDENTITY_ALREADY_OWNED,
            detail="Identity already owned",
        )

    sent_to, cooldown = await perform_otp_send(
        redis, session, identifier, request, OTPPurpose.IDENTITY
    )
    return IdentityOTPSentResponse(sent_to=sent_to, retry_after=cooldown)


@router.post(
    "/identity/verify",
    summary="Verify OTP and apply identity change",
    response_model=None,
    responses={
        400: {"description": "Invalid or expired code"},
        401: {"description": "Not authenticated"},
        403: {"description": "The identity belongs to a suspended account"},
        409: {"description": "Merge conflict", "model": MergeConflictResponse},
        429: {"description": "Too many attempts"},
    },
)
async def verify_identity(
    body: IdentityVerifyRequest,
    user: CurrentUser,
    session: DbSession,
    redis: RedisConn,
    ip: ClientIP,
) -> ProfileResponse | JSONResponse:
    """Verify OTP, then add/replace identity or merge users.

    Guessing the code here absorbs whoever owns the identity, so the attempts
    are bounded exactly like the login ones.
    """
    identifier = body.identifier
    is_email = "@" in identifier

    # Deliberately the login counter rather than one of its own: the budget of
    # guesses protects an identifier, not a code, and a login code and an
    # identity code can be in flight for the same person at once. Counting them
    # apart would double what an attacker is allowed to throw at them.
    verify_retry = await check_otp_verify(redis, identifier, ip)
    if verify_retry is not None:
        raise ApiError(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code=ErrorCode.TOO_MANY_ATTEMPTS,
            detail="Too many attempts",
            headers={"Retry-After": str(verify_retry)},
        )

    otp = await find_valid_otp(session, identifier, body.code, OTPPurpose.IDENTITY)
    if not otp:
        await record_otp_verify_failure(
            redis,
            identifier,
            ip,
            code_pending=await has_pending_otp(session, identifier),
        )
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            code=ErrorCode.INVALID_CODE,
            detail="Invalid or expired code",
        )

    await reset_otp_limits(redis, identifier)

    # Look for another user owning this identity
    if is_email:
        other_stmt = select(User).where(User.email == identifier)
    else:
        other_stmt = select(User).where(User.phone == identifier)

    other_result = await session.execute(other_stmt)
    other_user = other_result.scalar_one_or_none()

    if other_user and other_user.id != user.id:
        # Merging would take the account out of its suspension.
        if other_user.suspended_at:
            raise ApiError(
                status_code=status.HTTP_403_FORBIDDEN,
                code=ErrorCode.ACCOUNT_SUSPENDED,
                detail="Account suspended",
            )

        # Check if merge would lose the other user's second identity
        if is_email and other_user.phone:
            lost = {"type": "phone", "value": other_user.phone}
        elif not is_email and other_user.email:
            lost = {"type": "email", "value": other_user.email}
        else:
            lost = None

        if lost and not body.force:
            return JSONResponse(
                status_code=status.HTTP_409_CONFLICT,
                content={
                    "detail": "merge_conflict",
                    "lost_identity": lost,
                },
            )

        await consume_otp(session, otp)

        # Move the identity: clear on absorbed first to avoid UNIQUE violation
        if is_email:
            other_user.email = None
        else:
            other_user.phone = None

        session.add(other_user)
        await session.flush()

        if is_email:
            user.email = identifier
        else:
            user.phone = identifier

        session.add(user)
        await session.flush()

        dropped = await merge_users(session, redis, initiator=user, absorbed=other_user)
    else:
        dropped = BandFiles()
        await consume_otp(session, otp)

        if is_email:
            user.email = identifier
        else:
            user.phone = identifier

        session.add(user)

    await session.commit()
    await dropped.delete()
    await session.refresh(user)

    return _profile_response(user)


# --- Data export ---


@router.get(
    "/export",
    summary="Export personal data",
    response_class=Response,
    responses={
        200: {
            "content": {"application/json": {}},
            "description": "The user's personal data as a downloadable file",
        },
        401: {"description": "Not authenticated"},
        429: {"description": "Too many exports today"},
    },
)
async def export_personal_data(
    user: CurrentUser,
    session: DbSession,
    redis: RedisConn,
) -> Response:
    """Download every personal datum held about the user, as portable JSON."""
    retry_after = await check_export_quota(redis, user.id)
    if retry_after is not None:
        raise ApiError(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            code=ErrorCode.TOO_MANY_EXPORTS,
            detail="Too many exports today, try again later",
            headers={"Retry-After": str(retry_after)},
        )

    payload = await build_export(session, user)
    filename = f"fanfaron-export-{datetime.now(UTC):%Y-%m-%d}.json"
    return Response(
        content=json.dumps(payload, indent=2, ensure_ascii=False),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


# --- Account closure ---


@router.get(
    "/deletion-blockers",
    summary="Bands blocking account closure",
    responses={401: {"description": "Not authenticated"}},
)
async def deletion_blockers(
    user: CurrentUser,
    session: DbSession,
) -> DeletionBlockersResponse:
    """List bands where the user is the only board member, blocking closure."""
    return DeletionBlockersResponse(bands=await sole_board_bands(session, user.id))


@router.delete(
    "",
    summary="Close account",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        409: {"description": "Sole board member of one or more bands"},
    },
    dependencies=[Depends(defer_follow_ups)],
)
async def close_account_endpoint(
    user: CurrentUser,
    session: DbSession,
    redis: RedisConn,
    response: Response,
) -> None:
    """Permanently close the account: anonymize data, sever memberships, log out."""
    blockers = await sole_board_bands(session, user.id)
    if blockers:
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            code=ErrorCode.BOARD_HANDOVER_REQUIRED,
            detail=f"Hand over the board of {', '.join(blockers)} first",
            params={"bands": ", ".join(blockers)},
        )

    await close_account(session, redis, user)
    clear_session_cookie(response)


@router.delete(
    "/identity",
    summary="Remove an identity",
    responses={
        400: {"description": "Cannot remove last identity"},
        401: {"description": "Not authenticated"},
    },
)
async def delete_identity(
    body: IdentityDeleteRequest,
    user: CurrentUser,
    session: DbSession,
) -> ProfileResponse:
    """Remove an email or phone identity."""
    if body.type == "email":
        if not user.phone:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.LAST_IDENTITY,
                detail="Cannot remove last identity",
            )

        user.email = None
    else:
        if not user.email:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.LAST_IDENTITY,
                detail="Cannot remove last identity",
            )

        user.phone = None

    session.add(user)
    await session.commit()
    await session.refresh(user)

    return _profile_response(user)
