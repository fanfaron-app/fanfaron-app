"""The getting started card of a new band, for its board."""

from datetime import UTC, datetime

from fastapi import APIRouter, status

from fanfaron.routers.dependencies import (
    BandFanfare,
    BoardMember,
    DbSession,
    allowed_when_read_only,
)
from fanfaron.schemas import DocModel
from fanfaron.services.getting_started import StepKey, card_for, close_card

router = APIRouter(prefix="/api/fanfare/{slug}/getting-started", tags=["fanfares"])


class GettingStartedStep(DocModel):
    """One step of the card."""

    key: StepKey
    done: bool


class GettingStartedResponse(DocModel):
    """The steps a new band takes first."""

    steps: list[GettingStartedStep]
    """In the order shown. A step whose feature is off is left out."""
    invited: int
    """How many musicians the board invited, joined or not."""
    closed: bool
    """Whether the calling board member closed the card in the feed. The
    navigation still leads to it."""


@router.get(
    "",
    summary="Get the getting started card of a new band",
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
)
async def get_getting_started(
    fanfare: BandFanfare, musician: BoardMember, session: DbSession
) -> GettingStartedResponse | None:
    """The card, or null when the band has none: a band created before the
    card or too long ago, or every step done."""
    card = await card_for(session, fanfare, datetime.now(UTC))
    if card is None:
        return None

    return GettingStartedResponse(
        steps=[
            GettingStartedStep(key=key, done=done) for key, done in card.steps.items()
        ],
        invited=card.invited,
        closed=musician.getting_started_closed_at is not None,
    )


@router.post(
    "/close",
    summary="Close the getting started card",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        401: {"description": "Not authenticated"},
        403: {"description": "Not a board member"},
    },
)
@allowed_when_read_only
async def close_getting_started(musician: BoardMember, session: DbSession) -> None:
    """Hide the card from the feed of the calling board member only."""
    await close_card(session, musician, datetime.now(UTC))
