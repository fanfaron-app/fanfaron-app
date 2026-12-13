"""What the backoffice home shows: what waits for the team, and how the app is used.

Demo bands and their made-up musicians are left out everywhere: they are no
one's real band, and fifteen of them per demo would bury the real accounts.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import ColumnElement, Label, and_, or_

# SQLAlchemy's own select, for rows of plain columns: SQLModel's types four
# columns at most, and its rows as nested tuples.
from sqlalchemy import select as sa_select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlmodel import col, exists, func, select
from sqlmodel.sql.expression import SelectOfScalar

from fanfaron.config import settings
from fanfaron.models import (
    Activity,
    ClientVersion,
    Fanfare,
    Invitation,
    InvitationKind,
    Musician,
    Payment,
    PaymentStatus,
    Subscription,
    SubscriptionStatus,
    User,
)
from fanfaron.models.base import ActivityType, InvitationOutcome, MusicianRole
from fanfaron.services.cover import (
    Cover,
    CoverState,
    cover_from,
    covers_by_band,
    launched,
    read_only_since,
)
from fanfaron.services.deletion import deletion_due_at
from fanfaron.services.getting_started import GettingStarted, StepKey, card_for
from fanfaron.services.identifier import InvalidIdentifierError, normalize_identifier
from fanfaron.services.invitations import EXPIRED_SHOWN
from fanfaron.services.search import holds

STALE_INVITATION = timedelta(days=7)
"""How long a board invitation waits before the team is told."""
QUIET_BAND = timedelta(days=14)
"""How long a new band may stay without activity before it shows as quiet."""
COVER_WARNING = timedelta(days=30)
"""How soon before the end of its cover a band shows."""
BUILDS_WINDOW = timedelta(days=30)
"""How far back the app builds in use are listed."""
LIST_LIMIT = 50
"""The most rows a list of the home shows."""
BUILDS_SHOWN = 10
"""How many builds the home lists: each deployment makes a new one."""


@dataclass(frozen=True)
class WaitingInvitation:
    """A board invitation nobody answered."""

    fanfare: Fanfare
    contact: str
    invited_at: datetime
    board_joined: bool
    """Whether anyone joined the band's board yet."""
    expired: bool
    """Nobody answered in time."""


@dataclass(frozen=True)
class NewBand:
    """A band whose board still has first steps to take."""

    fanfare: Fanfare
    card: GettingStarted
    last_activity: datetime | None
    board_joined: bool

    @property
    def steps_done(self) -> int:
        """How many steps the board took."""
        return sum(self.card.steps.values())

    @property
    def steps_left(self) -> list[StepKey]:
        """The steps still to take, in the order of the card."""
        return [step for step, done in self.card.steps.items() if not done]


@dataclass(frozen=True)
class BandlessAccount:
    """An account that used the app and belongs to no band."""

    user: User
    opened_demo: bool


@dataclass(frozen=True)
class BandCoverRow:
    """A band whose cover ends soon, or has ended."""

    fanfare: Fanfare
    cover: Cover
    read_only_since: datetime | None = None


@dataclass(frozen=True)
class SeenBuild:
    """A build of the app that accounts ran lately."""

    platform: str
    build: str
    native_build: str | None
    accounts: int
    last_seen: datetime


@dataclass(frozen=True)
class Adoption:
    """How much the app is used now."""

    accounts: int
    active_7d: int
    active_30d: int
    bands: int
    active_bands_7d: int
    new_accounts_30d: int
    new_without_band_30d: int
    demos_opened_30d: int
    demos_opened_by_bandless_30d: int


@dataclass(frozen=True)
class CoverCounts:
    """How many bands are in each cover state."""

    free: int
    covered: int
    read_only: int


@dataclass(frozen=True)
class Covers:
    """The bands to look at about their cover, once billing is launched."""

    ending: list[BandCoverRow]
    read_only: list[BandCoverRow]
    counts: CoverCounts


@dataclass(frozen=True)
class SearchResults:
    """The accounts and bands that match a search."""

    users: list[User]
    fanfares: list[Fanfare]


def real_band() -> ColumnElement[bool]:
    """A band of real people: not a demo band."""
    return col(Fanfare.demo_owner_id).is_(None)


def real_user() -> ColumnElement[bool]:
    """A real account: not a made-up musician of a demo band."""
    return col(User.demo_fanfare_id).is_(None)


def used_the_app() -> ColumnElement[bool]:
    """Whether someone ever opened the app with the account.

    An invitation makes an account at once: one declined or cancelled leaves
    behind an account that nobody ever used.
    """
    return exists().where(col(ClientVersion.user_id) == User.id)


def live_bands() -> SelectOfScalar[UUID]:
    """The real bands that are not about to be deleted."""
    return select(Fanfare.id).where(
        real_band(), col(Fanfare.deletion_requested_at).is_(None)
    )


def in_a_band(user_id: Any = User.id) -> ColumnElement[bool]:
    """Whether the account is in a real band, or invited to one."""
    real_bands = select(Fanfare.id).where(real_band())
    return or_(
        exists().where(
            col(Musician.user_id) == user_id,
            col(Musician.left_at).is_(None),
            col(Musician.fanfare_id).in_(real_bands),
        ),
        exists().where(
            col(Invitation.user_id) == user_id,
            col(Invitation.resolved_at).is_(None),
            col(Invitation.expires_at) > datetime.now(UTC),
            col(Invitation.fanfare_id).in_(real_bands),
        ),
    )


def _board_joined() -> Label[bool]:
    """Whether someone sits on the band's board, invitation accepted."""
    board = aliased(Musician)
    return (
        exists()
        .where(
            col(board.fanfare_id) == Fanfare.id,
            col(board.role) == MusicianRole.BOARD,
            col(board.left_at).is_(None),
        )
        .label("board_joined")
    )


async def waiting_board_invitations(
    session: AsyncSession, now: datetime
) -> list[WaitingInvitation]:
    """The board invitations the team sent over a week ago and still not
    answered, oldest first. Those a band sends in the app are its own
    business. The bands about to be deleted are left out.

    One that expired stays while the band has nobody on its board, the person
    was not invited again and its contact is still known, so a band left empty
    is not lost from view.
    """
    joined = _board_joined()
    later = aliased(Invitation)
    result = await session.execute(
        select(Invitation, Fanfare, joined)
        .join(Fanfare, col(Fanfare.id) == Invitation.fanfare_id)
        .where(
            col(Invitation.kind) == InvitationKind.BAND,
            col(Invitation.role) == MusicianRole.BOARD,
            col(Invitation.invited_by_id).is_(None),
            or_(
                col(Invitation.resolved_at).is_(None),
                and_(
                    col(Invitation.outcome) == InvitationOutcome.EXPIRED,
                    col(Invitation.expires_at) > now - EXPIRED_SHOWN,
                    ~joined.element,
                    ~exists().where(
                        col(later.fanfare_id) == col(Invitation.fanfare_id),
                        col(later.user_id) == col(Invitation.user_id),
                        col(later.created_at) > col(Invitation.created_at),
                    ),
                ),
            ),
            col(Invitation.created_at) <= now - STALE_INVITATION,
            col(Fanfare.deletion_requested_at).is_(None),
            real_band(),
        )
        .order_by(col(Invitation.created_at))
        .limit(LIST_LIMIT)
    )
    invitations = []
    for invitation, fanfare, board_joined in result.all():
        invitations.append(
            WaitingInvitation(
                fanfare=fanfare,
                contact=invitation.identifier or "",
                invited_at=invitation.created_at,
                board_joined=board_joined,
                expired=invitation.expires_at <= now,
            )
        )
    return invitations


async def _last_activities(
    session: AsyncSession, fanfare_ids: list[UUID]
) -> dict[UUID, datetime]:
    """When each band last had something in its feed."""
    result = await session.execute(
        sa_select(Activity.fanfare_id, func.max(Activity.created_at))
        .where(col(Activity.fanfare_id).in_(fanfare_ids))
        .group_by(col(Activity.fanfare_id))
    )
    return dict(result.tuples().all())


async def new_bands_with_steps_left(
    session: AsyncSession, now: datetime
) -> list[NewBand]:
    """The bands that still show their getting started card, newest first."""
    lifetime = timedelta(days=settings.getting_started_lifetime_days)
    result = await session.execute(
        select(Fanfare, _board_joined())
        .where(
            col(Fanfare.shows_getting_started).is_(True),
            col(Fanfare.created_at) > now - lifetime,
            real_band(),
        )
        .order_by(col(Fanfare.created_at).desc())
    )
    # Not limited in SQL: the bands that took every step are only known once
    # their card is read, and would take the place of those with steps left.
    candidates = result.all()
    last = await _last_activities(session, [fanfare.id for fanfare, _ in candidates])
    bands = []
    for fanfare, board_joined in candidates:
        card = await card_for(session, fanfare, now)
        if card is not None:
            bands.append(
                NewBand(fanfare, card, last.get(fanfare.id), board_joined=board_joined)
            )
        if len(bands) == LIST_LIMIT:
            break
    return bands


def is_quiet(band: NewBand, now: datetime) -> bool:
    """Whether a new band has had nothing in its feed for a while."""
    return band.last_activity is not None and band.last_activity <= now - QUIET_BAND


async def bandless_accounts(session: AsyncSession) -> list[BandlessAccount]:
    """The accounts that used the app and are in no band, newest first."""
    demo = aliased(Fanfare)
    result = await session.execute(
        select(
            User,
            exists().where(col(demo.demo_owner_id) == User.id).label("opened_demo"),
        )
        .where(
            real_user(),
            ~in_a_band(),
            used_the_app(),
        )
        .order_by(col(User.created_at).desc())
        .limit(LIST_LIMIT)
    )
    return [
        BandlessAccount(user=user, opened_demo=opened) for user, opened in result.all()
    ]


async def bands_being_deleted(session: AsyncSession) -> list[tuple[Fanfare, datetime]]:
    """The bands whose deletion was asked for, with when they go, soonest first."""
    result = await session.execute(
        select(Fanfare)
        .where(col(Fanfare.deletion_requested_at).is_not(None), real_band())
        .order_by(col(Fanfare.deletion_requested_at))
    )
    bands = []
    for fanfare in result.scalars():
        due = deletion_due_at(fanfare)
        assert due is not None  # only the bands with a request are selected
        bands.append((fanfare, due))
    return bands


STUCK_AFTER = timedelta(days=1)
"""A payment still waiting for Mollie's answer after this long is stuck: the
daily job looked for it at least once."""


@dataclass(frozen=True)
class BillingAlerts:
    """What in billing needs the team."""

    past_due: list[Subscription]
    """Subscriptions whose payment failed, oldest failure first."""
    stuck: list[Payment]
    """Payments still waiting for Mollie's answer, oldest first."""


async def billing_alerts(session: AsyncSession, now: datetime) -> BillingAlerts:
    """The subscriptions past due and the payments stuck before Mollie."""
    past_due = await session.execute(
        select(Subscription)
        .where(Subscription.status == SubscriptionStatus.PAST_DUE)
        .order_by(col(Subscription.past_due_on))
    )
    stuck = await session.execute(
        select(Payment)
        .where(
            Payment.status == PaymentStatus.CREATING,
            col(Payment.created_at) < now - STUCK_AFTER,
        )
        .order_by(col(Payment.created_at))
    )
    return BillingAlerts(list(past_due.scalars()), list(stuck.scalars()))


async def band_covers(session: AsyncSession, now: datetime) -> Covers | None:
    """The bands whose cover ends within 30 days, and the read-only ones.

    None while billing is not launched: every band is covered until then.
    """
    if not launched(now):
        return None
    result = await session.execute(
        select(Fanfare)
        .where(col(Fanfare.deletion_requested_at).is_(None), real_band())
        .order_by(col(Fanfare.name))
    )
    fanfares = list(result.scalars())
    every_cover = await covers_by_band(
        session, [fanfare.id for fanfare in fanfares], revoked=True
    )
    ending, read_only = [], []
    counts = dict.fromkeys(CoverState, 0)
    for fanfare in fanfares:
        covers = every_cover[fanfare.id]
        cover = cover_from(fanfare, [c for c in covers if c.revoked_at is None], now)
        counts[cover.state] += 1
        if cover.state == CoverState.READ_ONLY:
            since = read_only_since(fanfare, covers, now)
            read_only.append(BandCoverRow(fanfare, cover, read_only_since=since))
        elif cover.until is not None and cover.until <= now + COVER_WARNING:
            ending.append(BandCoverRow(fanfare, cover))
    ending.sort(key=lambda row: row.cover.until or now)
    read_only.sort(key=lambda row: row.read_only_since or now)
    return Covers(
        ending=ending,
        read_only=read_only,
        counts=CoverCounts(
            free=counts[CoverState.FREE],
            covered=counts[CoverState.COVERED],
            read_only=counts[CoverState.READ_ONLY],
        ),
    )


async def _count(session: AsyncSession, query: SelectOfScalar[int]) -> int:
    """The number a counting query returns."""
    return (await session.execute(query)).scalar_one()


async def active_accounts(session: AsyncSession, since: datetime) -> int:
    """How many real accounts used the app since then."""
    return await _count(
        session,
        select(func.count(func.distinct(ClientVersion.user_id)))
        .join(User, col(User.id) == ClientVersion.user_id)
        .where(col(ClientVersion.updated_at) >= since, real_user()),
    )


async def adoption(session: AsyncSession, now: datetime) -> Adoption:
    """How much the app is used now.

    The accounts counted are those someone used. A band is active when
    something new showed in its feed in the last 7 days; the events marked as
    held do not count, as the app adds them by itself.
    """
    month_ago = now - timedelta(days=30)
    week_ago = now - timedelta(days=7)
    new_users = select(User).where(
        real_user(), used_the_app(), col(User.created_at) >= month_ago
    )
    new_ids = new_users.with_only_columns(col(User.id))
    demo_owner = aliased(User)
    opened_demos = (
        select(func.count())
        .select_from(Fanfare)
        .join(demo_owner, col(demo_owner.id) == Fanfare.demo_owner_id)
        .where(col(Fanfare.demo_opened_at) >= month_ago)
    )
    owner_in_a_band = in_a_band(demo_owner.id)
    return Adoption(
        accounts=await _count(
            session,
            select(func.count()).select_from(User).where(real_user(), used_the_app()),
        ),
        active_7d=await active_accounts(session, week_ago),
        active_30d=await active_accounts(session, month_ago),
        bands=await _count(
            session,
            select(func.count())
            .select_from(Fanfare)
            .where(col(Fanfare.id).in_(live_bands())),
        ),
        active_bands_7d=await _count(
            session,
            select(func.count(func.distinct(Activity.fanfare_id))).where(
                col(Activity.created_at) >= week_ago,
                col(Activity.type) != ActivityType.EVENT_HELD,
                col(Activity.fanfare_id).in_(live_bands()),
            ),
        ),
        new_accounts_30d=await _count(
            session, select(func.count()).select_from(new_users.subquery())
        ),
        new_without_band_30d=await _count(
            session,
            select(func.count())
            .select_from(User)
            .where(col(User.id).in_(new_ids), ~in_a_band()),
        ),
        demos_opened_30d=await _count(session, opened_demos),
        demos_opened_by_bandless_30d=await _count(
            session, opened_demos.where(~owner_in_a_band)
        ),
    )


async def seen_builds(session: AsyncSession, now: datetime) -> list[SeenBuild]:
    """The builds of the app accounts ran in the last 30 days, latest seen first."""
    last_seen = func.max(ClientVersion.updated_at)
    result = await session.execute(
        sa_select(
            col(ClientVersion.platform),
            col(ClientVersion.build),
            col(ClientVersion.native_build),
            func.count(func.distinct(col(ClientVersion.user_id))),
            last_seen,
        )
        .where(col(ClientVersion.updated_at) >= now - BUILDS_WINDOW)
        .group_by(
            col(ClientVersion.platform),
            col(ClientVersion.build),
            col(ClientVersion.native_build),
        )
        .order_by(last_seen.desc())
    )
    return [SeenBuild(*row) for row in result.all()]


async def search(session: AsyncSession, text: str) -> SearchResults:
    """The real accounts and bands that match the text, accents and case aside.

    An account matches on its name or e-mail address, or on its phone number
    when the text is one, however it is written.
    """
    text = text.strip()
    user_match = [holds(col(User.name), text), holds(col(User.email), text)]
    try:
        phone = normalize_identifier(text)
    except InvalidIdentifierError:
        phone = None
    if phone is not None and "@" not in phone:
        user_match.append(col(User.phone) == phone)
    users = await session.execute(
        select(User)
        .where(real_user(), or_(*user_match))
        .order_by(col(User.name))
        .limit(LIST_LIMIT)
    )
    fanfares = await session.execute(
        select(Fanfare)
        .where(
            real_band(),
            or_(holds(col(Fanfare.name), text), holds(col(Fanfare.slug), text)),
        )
        .order_by(col(Fanfare.name))
        .limit(LIST_LIMIT)
    )
    return SearchResults(users=list(users.scalars()), fanfares=list(fanfares.scalars()))
