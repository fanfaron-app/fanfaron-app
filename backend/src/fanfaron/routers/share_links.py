"""Where the short links to events, pieces, setlists and announcements lead."""

from typing import Literal

from fastapi import APIRouter, status
from sqlmodel import select

from fanfaron.errors import ApiError, ErrorCode
from fanfaron.models import Event, Musician
from fanfaron.routers.dependencies import CurrentUser, DbSession, require_identity
from fanfaron.schemas import DocModel
from fanfaron.services.roster import has_band_access
from fanfaron.services.share_links import SHARE_LETTERS, find_by_code, target_path

router = APIRouter(prefix="/api/share-links", tags=["share-links"])


class ShareLinkTarget(DocModel):
    """Where a short link leads."""

    path: str
    """The page of the app, from the root of the site."""


def _not_found() -> ApiError:
    """The answer for a link that leads nowhere for the caller."""
    return ApiError(
        status_code=status.HTTP_404_NOT_FOUND,
        code=ErrorCode.NOT_FOUND,
        detail="Link not found",
    )


@router.get(
    "/{letter}/{code}",
    summary="Where a short link leads",
    responses={404: {"description": "No such link, or not for the caller"}},
)
async def resolve_share_link(
    letter: Literal["e", "p", "s", "a"],
    code: str,
    user: CurrentUser,
    session: DbSession,
) -> ShareLinkTarget:
    """The page a short link leads to, for a member of its band. The letter
    tells an event (e), a piece (p), a setlist (s) or an announcement (a).
    Anyone else gets the same answer as for a link that does not exist."""
    require_identity(user)
    kind = SHARE_LETTERS[letter]
    found = await find_by_code(session, kind, code, with_deleted=True)
    if not found:
        raise _not_found()

    target, fanfare = found
    musician = (
        await session.execute(
            select(Musician).where(
                Musician.user_id == user.id, Musician.fanfare_id == fanfare.id
            )
        )
    ).scalar_one_or_none()
    if musician is None or not has_band_access(musician):
        raise _not_found()

    # Only the board still opens a deleted event.
    if (
        isinstance(target, Event)
        and target.deleted_at is not None
        and not musician.is_board
    ):
        raise _not_found()

    return ShareLinkTarget(path=target_path(kind, fanfare.slug, target.id))
