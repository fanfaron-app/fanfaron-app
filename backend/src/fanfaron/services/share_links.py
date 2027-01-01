"""Short links to the events, pieces, setlists and announcements of a band,
and what they lead to."""

from typing import Literal, cast
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession
from sqlmodel import col, select

from fanfaron.hidden_events import WITH_HIDDEN_EVENTS
from fanfaron.models import Announcement, Event, Fanfare, Piece, Setlist
from fanfaron.models.fanfare import feature_available

ShareKind = Literal["event", "piece", "setlist", "announcement"]

# The letter of each kind in a short link, such as /e/<code> for an event.
SHARE_LETTERS: dict[str, ShareKind] = {
    "e": "event",
    "p": "piece",
    "s": "setlist",
    "a": "announcement",
}

Target = Event | Piece | Setlist | Announcement

_MODELS: dict[ShareKind, type[Target]] = {
    "event": Event,
    "piece": Piece,
    "setlist": Setlist,
    "announcement": Announcement,
}

# The section a band must have on for each kind of link to lead somewhere.
_SECTIONS: dict[ShareKind, str] = {
    "event": "events",
    "piece": "partitions",
    "setlist": "setlists",
    "announcement": "announcements",
}


async def _open(
    session: AsyncSession, kind: ShareKind, target: Target | None
) -> tuple[Target, Fanfare] | None:
    """The target and its band, while a link may lead to it: it exists, and
    its band has the section on and is not being deleted."""
    if target is None:
        return None

    fanfare = await session.get(Fanfare, target.fanfare_id)
    if (
        fanfare is None
        or fanfare.deletion_requested_at is not None
        or not feature_available(fanfare, _SECTIONS[kind])
    ):
        return None

    return target, fanfare


async def find_target(
    session: AsyncSession, kind: ShareKind, target_id: UUID
) -> tuple[Target, Fanfare] | None:
    """The event, piece, setlist or announcement with this id, and its
    band."""
    target = cast("Target | None", await session.get(_MODELS[kind], target_id))
    return await _open(session, kind, target)


async def find_by_code(
    session: AsyncSession, kind: ShareKind, code: str, *, with_hidden: bool = False
) -> tuple[Target, Fanfare] | None:
    """The event, piece, setlist or announcement a short link leads to, and
    its band. A deleted event or a draft is found `with_hidden`
    only."""
    model = _MODELS[kind]
    result = await session.execute(
        select(model)
        .where(col(model.share_code) == code)
        .execution_options(**(WITH_HIDDEN_EVENTS if with_hidden else {}))
    )
    return await _open(
        session, kind, cast("Target | None", result.scalar_one_or_none())
    )


def target_path(kind: ShareKind, slug: str, target_id: UUID) -> str:
    """The page of the app a link leads to."""
    if kind == "event":
        return f"/fanfare/{slug}/events/{target_id}"

    if kind == "piece":
        return f"/fanfare/{slug}/partitions/{target_id}"

    if kind == "announcement":
        return f"/fanfare/{slug}/announcements/{target_id}"

    return f"/fanfare/{slug}/partitions/setlists/{target_id}"
