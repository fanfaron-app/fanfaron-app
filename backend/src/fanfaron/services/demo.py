"""Demo bands: a band full of made-up content, for one account to try the app.

Each account has at most one, and it may have a second band, to show what a
musician of two bands sees. Both are real bands in the database, flagged by
`Fanfare.demo_owner_id`, so every page works on them unchanged. Its musicians
are made-up accounts that nobody can sign in as, and nothing it does reaches
anyone: the code that sends messages, bills or lists bands leaves it out.

The texts come from `fanfaron.demo.content`, in the owner's language, and the
dates follow today's in the owner's time zone. The store screenshots use the
same band, built by `scripts/seed_demo.py`.
"""

import random
import re
import unicodedata
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import python_avatars as pa
from sqlalchemy import delete, exists
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.demo.content import TEXTS, Texts
from fanfaron.models import (
    Activity,
    Announcement,
    Attendance,
    AttendanceStatus,
    Diet,
    Event,
    EventGroup,
    EventOrganizer,
    EventSetlist,
    EventType,
    Expense,
    ExpenseCategory,
    ExpenseStatus,
    Fanfare,
    GarmentCut,
    GarmentSize,
    Instrument,
    InstrumentKind,
    Musician,
    MusicianRole,
    Part,
    Piece,
    PieceArranger,
    Setlist,
    SetlistItem,
    User,
    generate_slug,
)
from fanfaron.models.event_type import public_by_default
from fanfaron.models.instrument import instrument_label
from fanfaron.services import activity
from fanfaron.services.bands import add_band
from fanfaron.services.deletion import BandFiles, purge_fanfare
from fanfaron.services.event_mentions import event_mention
from fanfaron.services.expense_categories import DEFAULT_CATEGORIES
from fanfaron.services.notifications import recipient_locale, recipient_timezone
from fanfaron.services.storage import private_files, public_files

ASSETS = Path(__file__).parent.parent / "demo"

# The range ARCEP keeps for fiction: no line will ever answer these numbers,
# and the app refuses them wherever someone types a number.
FICTION_PHONES = "+3363998"
# The domain of the made-up addresses. `.invalid` never resolves (RFC 2606),
# and the app refuses such an address at sign-in and in invitations.
FICTION_DOMAIN = "demo.invalid"

K = InstrumentKind
BOARD = MusicianRole.BOARD
MEMBER = MusicianRole.MEMBER

# Who plays what, in the order of `Texts.musicians`. The owner of the band is
# the first one, a trumpet player on the board.
ROSTER = [
    (K.TRUMPET, BOARD),
    (K.TRUMPET, MEMBER),
    (K.TRUMPET, MEMBER),
    (K.TRUMPET, MEMBER),
    (K.TROMBONE, BOARD),
    (K.TROMBONE, MEMBER),
    (K.TROMBONE, MEMBER),
    (K.CLARINET, MEMBER),
    (K.CLARINET, MEMBER),
    (K.SAX_ALTO, MEMBER),
    (K.SAX_ALTO, MEMBER),
    (K.SAX_TENOR, MEMBER),
    (K.EUPHONIUM, MEMBER),
    (K.SOUSAPHONE, BOARD),
    (K.DRUMS, MEMBER),
    (K.SAX_TENOR, MEMBER),
]
OWNER, HUGO, LEA, MALIK, NADIA = 0, 1, 2, 3, 4
BASTIEN, ZOE, ROSA = 10, 11, 13
NEWCOMER = ZOE
# How far back the band's history goes: within the feed's retention, which
# would otherwise delete its first entries the night after it is built.
HISTORY_DAYS = 330
# The musicians shown with a phone number: few, as the fiction range is small.
WITH_PHONE = (HUGO, NADIA, 5, 9, ROSA)
# The musicians shown with their initials, as many members have no picture.
WITHOUT_AVATAR = (MALIK, 7, 12)
# The friendly faces and plain shirts among the drawings: no tears, no vomit,
# no slogans or real people on a shirt.
EYEBROWS = (
    pa.EyebrowType.DEFAULT,
    pa.EyebrowType.DEFAULT_NATURAL,
    pa.EyebrowType.FLAT_NATURAL,
    pa.EyebrowType.RAISED_EXCITED,
    pa.EyebrowType.RAISED_EXCITED_NATURAL,
    pa.EyebrowType.UP_DOWN_NATURAL,
)
EYES = (
    pa.EyeType.DEFAULT,
    pa.EyeType.HAPPY,
    pa.EyeType.SIDE,
    pa.EyeType.SQUINT,
    pa.EyeType.SURPRISED,
    pa.EyeType.WINK,
)
MOUTHS = (
    pa.MouthType.BIG_SMILE,
    pa.MouthType.DEFAULT,
    pa.MouthType.SERIOUS,
    pa.MouthType.SMILE,
    pa.MouthType.TWINKLE,
)
SHIRT_GRAPHICS = (
    pa.ClothingGraphic.NONE,
    pa.ClothingGraphic.BAT,
    pa.ClothingGraphic.BEAR,
    pa.ClothingGraphic.DEER,
    pa.ClothingGraphic.DIAMOND,
    pa.ClothingGraphic.PIZZA,
)

# In the order a band usually lists its sections.
INSTRUMENTS = [
    K.CLARINET,
    K.SAX_ALTO,
    K.TRUMPET,
    K.SAX_TENOR,
    K.TROMBONE,
    K.EUPHONIUM,
    K.SOUSAPHONE,
    K.DRUMS,
]

# The PDF of each part, from `scripts/demo/scores/build.py`, and who reads it.
PARTS = [
    ("clarinet", [K.CLARINET]),
    ("alto-sax", [K.SAX_ALTO]),
    ("trumpet", [K.TRUMPET]),
    ("tenor-sax", [K.SAX_TENOR]),
    ("trombone", [K.TROMBONE]),
    ("euphonium", [K.EUPHONIUM]),
    ("sousaphone", [K.SOUSAPHONE]),
    ("drums", [K.DRUMS]),
]

TRADITIONAL = None
# (file name, title, composer or TRADITIONAL, arranger, days since it was added)
PIECES = [
    ("when-the-saints", "When the Saints Go Marching In", TRADITIONAL, NADIA, 300),
    ("amazing-grace", "Amazing Grace", TRADITIONAL, NADIA, 280),
    ("oh-susanna", "Oh! Susanna", "Stephen Foster", NADIA, 200),
    ("ode-to-joy", "Ode to Joy", "Ludwig van Beethoven", ROSA, 150),
    ("jingle-bells", "Jingle Bells", "James Lord Pierpont", ROSA, 90),
    ("yankee-doodle", "Yankee Doodle", TRADITIONAL, NADIA, 4),
]
# How long each tune lasts, in seconds. Jingle Bells has none, so the concert
# setlist shows a total that leaves a tune out.
DURATIONS = {
    "when-the-saints": 3 * 60 + 10,
    "amazing-grace": 4 * 60 + 5,
    "oh-susanna": 2 * 60 + 40,
    "ode-to-joy": 3 * 60 + 30,
    "yankee-doodle": 1 * 60 + 55,
}
OLD_TUNES = [
    "when-the-saints",
    "oh-susanna",
    "yankee-doodle",
    "ode-to-joy",
    "when-the-saints",
]
CONCERT = [
    "amazing-grace",
    "when-the-saints",
    "oh-susanna",
    "ode-to-joy",
    "yankee-doodle",
    "jingle-bells",
]

P = AttendanceStatus.PRESENT
A = AttendanceStatus.ABSENT
M = AttendanceStatus.MAYBE
# The street party: one trombone short, so its section summary has something to
# say. None leaves a musician without an answer.
STREET_PARTY_ANSWERS = [P, P, P, M, P, A, None, P, P, P, A, M, P, P, P, None]

GARMENTS = [
    (GarmentCut.UNISEX, GarmentSize.M),
    (GarmentCut.FITTED, GarmentSize.S),
    (GarmentCut.UNISEX, GarmentSize.L),
    (GarmentCut.FITTED, GarmentSize.M),
    (GarmentCut.UNISEX, GarmentSize.XL),
    (GarmentCut.UNISEX, GarmentSize.S),
]
DIETS = [Diet.OMNIVORE] * 3 + [Diet.VEGETARIAN, Diet.OMNIVORE, Diet.VEGAN]


@dataclass
class DemoBand:
    """A demo band as built, with what the store screenshots open."""

    fanfare: Fanfare
    users: list[User]
    musicians: list[Musician]
    street_party: Event
    pieces: dict[str, Piece]
    setlists: list[Setlist]
    announcements: list[Announcement]
    # What it stored: the parts' PDFs get their thumbnails from it, and a band
    # that is not committed in the end has its files deleted.
    files: BandFiles


async def draw_avatar(key: str) -> str:
    """Draw a new avatar at random, with a friendly face, and store it. Returns
    its file name."""
    drawing = pa.Avatar.random(
        style=pa.AvatarStyle.CIRCLE,
        eyebrows=random.choice(EYEBROWS),
        eyes=random.choice(EYES),
        mouth=random.choice(MOUTHS),
        shirt_graphic=random.choice(SHIRT_GRAPHICS),
    ).render()
    return await public_files.save(drawing.encode(), f"avatar-demo-{key}.svg")


def _handle(name: str) -> str:
    """A name in plain lowercase letters, for an e-mail address."""
    ascii_name = (
        unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode("ascii")
    )
    return re.sub(r"[^a-z0-9]+", "", ascii_name.lower()) or "musician"


async def _free_phones(
    session: AsyncSession, count: int, rng: random.Random
) -> list[str]:
    """Numbers of the fiction range that no account holds yet."""
    taken = set(
        (
            await session.execute(
                select(User.phone).where(col(User.phone).startswith(FICTION_PHONES))
            )
        )
        .scalars()
        .all()
    )
    free = [
        number
        for number in (f"{FICTION_PHONES}{n:04d}" for n in range(10_000))
        if number not in taken
    ]
    return rng.sample(free, min(count, len(free)))


async def _add_musicians(
    session: AsyncSession,
    fanfare: Fanfare,
    owner: User,
    names: tuple[str, ...],
    files: BandFiles,
) -> list[User]:
    """The band's made-up musicians, as accounts that belong to the band. The
    owner takes the first place."""
    locale = recipient_locale(owner)
    # Drawn for this band: two demos built at once must not pick the same.
    phones = iter(
        await _free_phones(session, len(WITH_PHONE), random.Random(fanfare.id.int))
    )
    # Unique to this band: the addresses must not clash with another demo's.
    tag = fanfare.id.hex[-12:]
    users = [owner]
    for index, name in enumerate(names[1:], start=1):
        cut, size = GARMENTS[index % len(GARMENTS)]
        user = User(
            name=name,
            email=f"{_handle(name)}.{tag}@{FICTION_DOMAIN}",
            phone=next(phones, None) if index in WITH_PHONE else None,
            avatar=None,
            garment_cut=cut,
            garment_size=size,
            diet=DIETS[index % len(DIETS)],
            locale=locale,
            timezone=owner.timezone,
            demo_fanfare_id=fanfare.id,
        )
        if index not in WITHOUT_AVATAR:
            user.avatar = await draw_avatar(f"{fanfare.id.hex}-{index}")
            files.public.append(user.avatar)

        session.add(user)
        users.append(user)

    await session.flush()
    return users


def join(
    session: AsyncSession,
    fanfare: Fanfare,
    user: User,
    instrument: Instrument,
    role: MusicianRole,
) -> Musician:
    """Make a user a musician of a band."""
    musician = Musician(
        user_id=user.id,
        fanfare_id=fanfare.id,
        primary_instrument_id=instrument.id,
        role=role,
    )
    session.add(musician)
    return musician


def add_event(
    session: AsyncSession,
    fanfare: Fanfare,
    name: str | None,
    kind: EventType,
    start: datetime,
    end: datetime | None,
    *,
    location: str | None,
    confirmed: bool = True,
    all_day: bool = False,
    notes: str | None = None,
    meal: bool = False,
    group: EventGroup | None = None,
) -> Event:
    """An event of a band."""
    event = Event(
        fanfare_id=fanfare.id,
        group_id=group.id if group is not None else None,
        name=name,
        event_type=kind,
        start_date=start,
        end_date=end,
        all_day=all_day,
        location=location,
        notes=notes,
        meal_provided=meal,
        confirmation_status="CONFIRMED" if confirmed else "PENDING",
        is_public=public_by_default(kind),
    )
    session.add(event)
    return event


def _cite(label: str, slug: str, section: str, item_id: UUID) -> str:
    """A Markdown link to an item of the band, which the app shows as a pill."""
    return f"[{label}](/fanfare/{slug}/{section}/{item_id})"


def _answer(
    session: AsyncSession,
    event: Event,
    musicians: list[Musician],
    answers: list[AttendanceStatus | None],
) -> None:
    """Record each musician's answer to an event."""
    for musician, status in zip(musicians, answers, strict=True):
        if status is not None:
            session.add(
                Attendance(event_id=event.id, musician_id=musician.id, status=status)
            )


def _drawn_answers(
    rng: random.Random, count: int, answered: float, past: bool
) -> list[AttendanceStatus | None]:
    """Answers for an event the screenshots do not single out."""
    weights = [8, 2, 0] if past else [6, 2, 2]
    return [
        rng.choices([P, A, M], weights=weights)[0] if rng.random() < answered else None
        for _ in range(count)
    ]


async def _store_parts(
    session: AsyncSession,
    piece: Piece,
    slug: str,
    instruments: dict[InstrumentKind, Instrument],
    locale: str,
) -> list[str]:
    """Store a copy of a piece's PDFs and add its parts. Returns the stored
    names: each band owns its copies, which go with it."""
    names = []
    for suffix, kinds in PARTS:
        content = (ASSETS / "scores" / f"{slug}-{suffix}.pdf").read_bytes()
        label = instrument_label(kinds[0], locale)
        filename = await private_files.save(
            content, f"demo-{piece.fanfare_id.hex}-{slug}-{suffix}.pdf"
        )
        session.add(
            Part(
                piece_id=piece.id,
                filename=filename,
                original_name=f"{piece.title} - {label}.pdf",
                content_type="application/pdf",
                size=len(content),
                label=label,
                instruments=[instruments[kind] for kind in kinds],
            )
        )
        names.append(filename)

    return names


async def build_demo(session: AsyncSession, owner: User, now: datetime) -> DemoBand:
    """Add a demo band for an account, in its language and time zone.

    Flushed, not committed. The owner sits on its board and plays the trumpet.
    If the build fails, the files it stored are deleted.
    """
    files = BandFiles()
    try:
        return await _fill_demo(session, owner, now, files)
    except Exception:
        await files.delete()
        raise


async def _add_pieces(
    session: AsyncSession,
    fanfare_id: UUID,
    texts: Texts,
    musicians: list[Musician],
    instruments: dict[InstrumentKind, Instrument],
    locale: str,
    files: BandFiles,
) -> dict[str, Piece]:
    """Add the demo pieces with their parts, by slug."""
    pieces: dict[str, Piece] = {}
    for slug, title, composer, arranger, _added in PIECES:
        piece = Piece(
            fanfare_id=fanfare_id,
            title=title,
            composer=composer or texts.traditional,
            duration_seconds=DURATIONS.get(slug),
        )
        piece.arrangers = [
            PieceArranger(
                piece_id=piece.id, position=0, musician_id=musicians[arranger].id
            )
        ]
        session.add(piece)
        await session.flush()
        files.private.extend(
            await _store_parts(session, piece, slug, instruments, locale)
        )
        pieces[slug] = piece

    return pieces


async def _add_setlist(
    session: AsyncSession,
    fanfare_id: UUID,
    name: str,
    pieces: list[Piece],
    events: list[Event],
) -> Setlist:
    """Add a setlist of these pieces, played at these events."""
    setlist = Setlist(fanfare_id=fanfare_id, name=name)
    session.add(setlist)
    await session.flush()
    for position, piece in enumerate(pieces):
        session.add(
            SetlistItem(setlist_id=setlist.id, piece_id=piece.id, position=position)
        )

    for event in events:
        session.add(EventSetlist(event_id=event.id, setlist_id=setlist.id))

    return setlist


async def _add_expenses(
    session: AsyncSession,
    fanfare_id: UUID,
    texts: Texts,
    locale: str,
    musicians: list[Musician],
    wedding: Event,
    past_rehearsal: Event,
    now: datetime,
) -> list[tuple[Expense, int]]:
    """Add the demo expense claims, each with the index of who made it."""
    categories = await session.execute(
        select(ExpenseCategory).where(col(ExpenseCategory.fanfare_id) == fanfare_id)
    )
    by_name = {category.name: category for category in categories.scalars()}
    travel, food = (by_name[c.render(locale)] for c in DEFAULT_CATEGORIES)
    comments = texts.expense_comments
    # (who, event, category, cents, comment, days ago, status, days to decide)
    claims = [
        (HUGO, wedding, travel, 4280, comments[0], 11, ExpenseStatus.PENDING, 0),
        (ROSA, wedding, food, 3600, comments[1], 11, ExpenseStatus.REIMBURSED, 5),
        (BASTIEN, None, None, 2450, comments[2], 6, ExpenseStatus.PENDING, 0),
        (LEA, wedding, travel, 900, comments[3], 10, ExpenseStatus.REFUSED, 4),
        (MALIK, past_rehearsal, travel, 1500, comments[4], 4, ExpenseStatus.PENDING, 0),
    ]
    expenses = []
    for who, spent_at, category, cents, comment, days_ago, status, wait in claims:
        created = now - timedelta(days=days_ago, hours=2)
        decided = created + timedelta(days=wait) if wait else None
        expense = Expense(
            fanfare_id=fanfare_id,
            musician_id=musicians[who].id,
            event_id=spent_at.id if spent_at else None,
            spent_on=None if spent_at else created.date(),
            # The feed reads the category later, from code that cannot query.
            category=category,
            amount=cents,
            comment=comment,
            status=status,
            reimbursed_amount=cents if status == ExpenseStatus.REIMBURSED else None,
            board_note=texts.refusal_note if status == ExpenseStatus.REFUSED else None,
            decided_at=decided,
            created_at=created,
            updated_at=decided or created,
        )
        session.add(expense)
        expenses.append((expense, who))

    await session.flush()
    return expenses


def _event_history(
    session: AsyncSession,
    now: datetime,
    board: UUID,
    events: Iterable[tuple[Event, int, int | None]],
) -> list[tuple[datetime, Callable[[], Activity | None]]]:
    """The feed entries of the events planned, and of those confirmed since.

    Each event comes with how many days ago it was created, then confirmed.
    """
    history: list[tuple[datetime, Callable[[], Activity | None]]] = []
    for planned, created_days, confirmed_days in events:
        history.append(
            (
                now - timedelta(days=created_days, hours=6),
                partial(
                    activity.record_event_created,
                    session,
                    event=planned,
                    actor_id=board,
                ),
            )
        )
        if confirmed_days is not None:
            history.append(
                (
                    now - timedelta(days=confirmed_days, hours=6),
                    partial(
                        activity.record_event_status_change,
                        session,
                        event=planned,
                        actor_id=board,
                    ),
                )
            )

    return history


def _expense_history(
    session: AsyncSession,
    fanfare_id: UUID,
    expenses: list[tuple[Expense, int]],
    users: list[User],
    board: UUID,
) -> list[tuple[datetime, Callable[[], Activity | None]]]:
    """The feed entries of the expense claims and of the board's decisions."""
    history: list[tuple[datetime, Callable[[], Activity | None]]] = []
    for expense, who in expenses:
        history.append(
            (
                expense.created_at,
                partial(
                    activity.record_expense_submitted,
                    session,
                    expense=expense,
                    fanfare_id=fanfare_id,
                    actor_id=users[who].id,
                ),
            )
        )
        if expense.decided_at:
            history.append(
                (
                    expense.decided_at,
                    partial(
                        activity.record_expense_decision,
                        session,
                        expense=expense,
                        fanfare_id=fanfare_id,
                        actor_id=board,
                        owner_user_id=users[who].id,
                    ),
                )
            )

    return history


async def _fill_demo(
    session: AsyncSession, owner: User, now: datetime, files: BandFiles
) -> DemoBand:
    """Add the demo band, noting every file it stores in `files`."""
    locale = recipient_locale(owner)
    texts = TEXTS[locale]
    zone: ZoneInfo = recipient_timezone(owner)
    rng = random.Random("demo")
    today = now.astimezone(zone).date()

    def day(offset: int) -> date:
        """A day counted from today."""
        return today + timedelta(days=offset)

    def local(when: date, hour: int, minute: int = 0) -> datetime:
        """A time of day in the owner's time zone, as the UTC the models store."""
        return datetime.combine(when, time(hour, minute), zone).astimezone(UTC)

    fanfare = await add_band(
        session,
        Fanfare(
            name=texts.band,
            slug=generate_slug(texts.band),
            tagline=texts.demo_tagline,
            demo_owner_id=owner.id,
            demo_opened_at=now,
        ),
        INSTRUMENTS,
        locale,
    )
    rows = await session.execute(
        select(Instrument).where(col(Instrument.fanfare_id) == fanfare.id)
    )
    instruments = {InstrumentKind(i.kind): i for i in rows.scalars()}
    logo = (ASSETS / "logo.png").read_bytes()
    fanfare.logo = await public_files.save(logo, f"logo-{fanfare.id}-demo.png")
    files.public.append(fanfare.logo)

    users = await _add_musicians(session, fanfare, owner, texts.musicians, files)
    musicians = [
        join(session, fanfare, user, instruments[kind], role)
        for user, (kind, role) in zip(users, ROSTER, strict=True)
    ]
    await session.flush()

    room = texts.rehearsal_room
    rehearsal = EventType.REHEARSAL
    wedding_end = local(day(-12), 19)
    wedding = add_event(
        session,
        fanfare,
        texts.wedding,
        EventType.CONTRACT,
        local(day(-12), 14),
        wedding_end,
        location=texts.wedding_place,
    )
    past_rehearsal_end = local(day(-6), 22, 30)
    past_rehearsal = add_event(
        session,
        fanfare,
        None,
        rehearsal,
        local(day(-6), 20),
        past_rehearsal_end,
        location=room,
    )
    next_rehearsal = add_event(
        session,
        fanfare,
        None,
        rehearsal,
        local(day(1), 20),
        local(day(1), 22, 30),
        location=room,
    )
    street_party = add_event(
        session,
        fanfare,
        texts.street_party,
        EventType.CONTRACT,
        local(day(6), 15),
        local(day(6), 18),
        location=texts.street_party_place,
        notes=texts.street_party_notes,
    )
    market = add_event(
        session,
        fanfare,
        texts.market,
        EventType.BUSKING,
        local(day(8), 10),
        local(day(8), 12),
        location=texts.market_place,
    )
    later_rehearsals = [
        add_event(
            session,
            fanfare,
            None,
            rehearsal,
            local(day(offset), 20),
            local(day(offset), 22, 30),
            location=room,
        )
        for offset in (8, 22, 29, 36, 43)
    ]
    # The festival: a parade, the concert the same evening, a serenade the
    # morning after, shown together as a group.
    festival_group = EventGroup(fanfare_id=fanfare.id, name=texts.festival)
    session.add(festival_group)
    await session.flush()
    parade, festival, serenade = (
        add_event(
            session,
            fanfare,
            name,
            EventType.FESTIVAL,
            start,
            end,
            location=texts.festival_place,
            confirmed=False,
            meal=meal,
            group=festival_group,
        )
        for name, start, end, meal in (
            (texts.festival_parade, local(day(15), 10), local(day(15), 12), False),
            (texts.festival_concert, local(day(15), 20), local(day(15), 22), True),
            (texts.festival_serenade, local(day(16), 11), local(day(16), 12), False),
        )
    )
    charity_run = add_event(
        session,
        fanfare,
        texts.charity_run,
        EventType.VOLUNTEER,
        local(day(29), 9),
        local(day(29), 12),
        location=texts.charity_run_place,
        confirmed=False,
        meal=True,
    )
    await session.flush()

    count = len(musicians)
    _answer(session, street_party, musicians, STREET_PARTY_ANSWERS)
    _answer(session, wedding, musicians, _drawn_answers(rng, count, 1, past=True))
    _answer(
        session, past_rehearsal, musicians, _drawn_answers(rng, count, 1, past=True)
    )
    for event, answered in (
        (next_rehearsal, 0.8),
        (market, 0.6),
        (parade, 0.6),
        (festival, 0.5),
        (serenade, 0.4),
        (charity_run, 0.3),
        *zip(later_rehearsals, (0.6, 0.4, 0.3, 0.2, 0.1), strict=True),
    ):
        _answer(session, event, musicians, _drawn_answers(rng, count, answered, False))

    for event, organizer in (
        (wedding, OWNER),
        (street_party, NADIA),
        (market, HUGO),
        (festival, ROSA),
    ):
        session.add(
            EventOrganizer(event_id=event.id, musician_id=musicians[organizer].id)
        )

    pieces = await _add_pieces(
        session, fanfare.id, texts, musicians, instruments, locale, files
    )

    links = {
        **{
            key: _cite(pieces[slug].title, fanfare.slug, "partitions", pieces[slug].id)
            for key, slug in (
                ("grace", "amazing-grace"),
                ("joy", "ode-to-joy"),
                ("saints", "when-the-saints"),
                ("susanna", "oh-susanna"),
                ("yankee", "yankee-doodle"),
            )
        },
        "street_party": _cite(
            texts.street_party, fanfare.slug, "events", street_party.id
        ),
        # The festival is a group: its name says it, and no pill leads to a
        # group.
        "festival": texts.festival,
        "nadia": _cite(
            texts.musicians[NADIA],
            fanfare.slug,
            "settings/members",
            musicians[NADIA].id,
        ),
        "rosa": _cite(
            texts.musicians[ROSA], fanfare.slug, "settings/members", musicians[ROSA].id
        ),
    }
    for event, note in zip(
        (past_rehearsal, next_rehearsal, later_rehearsals[0]),
        texts.rehearsal_notes,
        strict=True,
    ):
        event.notes = note.format(**links)

    setlists = [
        await _add_setlist(
            session, fanfare.id, name, [pieces[s] for s in slugs], events
        )
        for name, slugs, events in (
            (texts.old_tunes_setlist, OLD_TUNES, [street_party, market]),
            (texts.concert_setlist, CONCERT, [festival]),
        )
    ]
    links["old_tunes"] = _cite(
        texts.old_tunes_setlist, fanfare.slug, "partitions/setlists", setlists[0].id
    )
    # The rehearsals by their day, such as "Friday, December 11".
    for key, event in (
        ("next_day", next_rehearsal),
        ("later_day", later_rehearsals[0]),
    ):
        label = event_mention(event).day_label(locale, zone, now)
        links[key] = _cite(label, fanfare.slug, "events", event.id)

    announcements = []
    for (title, content), author, days_ago in zip(
        texts.announcements, (ROSA, NADIA, OWNER), (1, 4, 10), strict=True
    ):
        created = now - timedelta(days=days_ago, hours=3)
        item = Announcement(
            fanfare_id=fanfare.id,
            author_id=musicians[author].id,
            title=title,
            content=content.format(**links),
            created_at=created,
            updated_at=created,
        )
        session.add(item)
        announcements.append((item, author))

    expenses = await _add_expenses(
        session, fanfare.id, texts, locale, musicians, wedding, past_rehearsal, now
    )

    board = owner.id
    history: list[tuple[datetime, Callable[[], Activity | None]]] = [
        (
            now - timedelta(days=HISTORY_DAYS),
            partial(
                activity.record_fanfare_created,
                session,
                fanfare_id=fanfare.id,
                actor_id=board,
            ),
        )
    ]
    for index, musician in enumerate(musicians):
        joined = (
            now - timedelta(days=7)
            if index == NEWCOMER
            else now - timedelta(days=HISTORY_DAYS, hours=-index)
        )
        history.append(
            (
                joined,
                partial(
                    activity.record_member_joined,
                    session,
                    fanfare_id=fanfare.id,
                    musician_id=musician.id,
                    actor_id=musician.user_id,
                ),
            )
        )

    for slug, _title, _composer, arranger, days_ago in PIECES:
        history.append(
            (
                now - timedelta(days=days_ago, hours=5),
                partial(
                    activity.record_piece_added,
                    session,
                    piece=pieces[slug],
                    actor_id=users[arranger].id,
                ),
            )
        )

    history.extend(
        _event_history(
            session,
            now,
            board,
            (
                (wedding, 40, 30),
                (street_party, 14, 3),
                (market, 12, 10),
                (festival, 8, None),
                (charity_run, 2, None),
            ),
        )
    )
    for item, author in announcements:
        history.append(
            (
                item.created_at,
                partial(
                    activity.record_announcement_published,
                    session,
                    announcement=item,
                    actor_id=users[author].id,
                ),
            )
        )

    history.extend(_expense_history(session, fanfare.id, expenses, users, board))
    for held, end in ((wedding, wedding_end), (past_rehearsal, past_rehearsal_end)):
        # As the scheduler records it, a little after the end.
        history.append(
            (
                end + timedelta(hours=1),
                partial(activity.record_event_held, session, held),
            )
        )

    # Created in time order, so the uuid7 keys the feed pages by follow the
    # backdated times.
    history.sort(key=lambda entry: entry[0])
    for when, record in history:
        entry = record()
        if entry is not None:
            entry.created_at = when

    await session.flush()

    return DemoBand(
        fanfare=fanfare,
        users=users,
        musicians=musicians,
        street_party=street_party,
        pieces=pieces,
        setlists=setlists,
        announcements=[item for item, _author in announcements],
        files=files,
    )


async def add_harbour(
    session: AsyncSession, fanfare: Fanfare, locale: str
) -> dict[InstrumentKind, Instrument]:
    """Add the band of the harbour, a small brass band, with its logo. Returns
    its instruments."""
    harbour = await add_band(
        session,
        fanfare,
        [K.TRUMPET, K.TROMBONE, K.SOUSAPHONE, K.DRUMS],
        locale,
    )
    rows = await session.execute(
        select(Instrument).where(col(Instrument.fanfare_id) == harbour.id)
    )
    instruments = {InstrumentKind(i.kind): i for i in rows.scalars()}
    logo = (ASSETS / "harbour.png").read_bytes()
    harbour.logo = await public_files.save(logo, f"logo-{harbour.id}-demo.png")
    return instruments


def add_concert(
    session: AsyncSession, harbour: Fanfare, texts: Texts, clashing: Event
) -> Event:
    """The harbour band's concert, which starts before an event ends."""
    start = clashing.start_date + timedelta(hours=2)
    return add_event(
        session,
        harbour,
        texts.concert,
        EventType.CONTRACT,
        start,
        start + timedelta(hours=3),
        location=texts.concert_place,
    )


def _clash_anchors(events: list[Event]) -> list[Event]:
    """Up to three events, on different days, for the second band to clash
    with: the first contract, then the first events of other days."""
    contract = next((e for e in events if e.event_type == EventType.CONTRACT), None)
    anchors: list[Event] = []
    for event in [contract, *events] if contract else events:
        if all(a.start_date.date() != event.start_date.date() for a in anchors):
            anchors.append(event)

    return anchors[:3]


def _same_day_slot(event: Event) -> tuple[datetime, datetime]:
    """Two hours on the day of an event, an hour clear of it: before it, or
    after it when before falls on another day."""
    end = event.start_date - timedelta(hours=1)
    start = end - timedelta(hours=2)
    if start.date() == event.start_date.date():
        return start, end

    start = (event.end_date or event.start_date) + timedelta(hours=1)
    return start, start + timedelta(hours=2)


async def _upcoming_events(
    session: AsyncSession, demo: Fanfare, now: datetime
) -> list[Event]:
    """The demo band's events still to come, with a time to clash with."""
    result = await session.execute(
        select(Event)
        .where(
            col(Event.fanfare_id) == demo.id,
            col(Event.start_date) > now,
            col(Event.end_date).is_not(None),
            col(Event.all_day).is_(False),
            col(Event.confirmation_status) != "CANCELLED",
        )
        .order_by(col(Event.start_date))
    )
    return list(result.scalars().all())


async def _demo_players(
    session: AsyncSession, demo: Fanfare, kinds: tuple[InstrumentKind, ...]
) -> list[tuple[User, InstrumentKind]]:
    """For each kind of instrument, the first made-up musician of the demo
    band who plays it."""
    result = await session.execute(
        select(User, Instrument.kind)
        .join(Musician, col(Musician.user_id) == User.id)
        .join(Instrument, col(Instrument.id) == Musician.primary_instrument_id)
        .where(
            col(Musician.fanfare_id) == demo.id,
            col(User.demo_fanfare_id) == demo.id,
        )
        .order_by(col(User.id))
    )
    first: dict[InstrumentKind, User] = {}
    for user, kind in result.all():
        first.setdefault(InstrumentKind(kind), user)

    return [(first[kind], kind) for kind in kinds if kind in first]


@dataclass
class SecondDemo:
    """The second band of a demo band, as built."""

    fanfare: Fanfare
    # A band that is not committed in the end has its files deleted.
    files: BandFiles


async def build_second_demo(
    session: AsyncSession, demo: Fanfare, owner: User, now: datetime
) -> SecondDemo:
    """Add the second band of a demo band, whose events clash with the demo's.

    Flushed, not committed. The owner plays the trumpet in it as a member,
    with a trumpet and the sousaphone of the demo. Its events clash with the
    demo's: a concert overlaps the first contract, unanswered; a rehearsal
    falls on the same day as another event; a rehearsal overlaps a third
    event, which the owner settled by being away. If the build fails, its logo
    is deleted.
    """
    locale = recipient_locale(owner)
    texts = TEXTS[locale]
    harbour = Fanfare(
        name=texts.other_band,
        slug=generate_slug(texts.other_band),
        demo_owner_id=owner.id,
        demo_parent_id=demo.id,
        demo_opened_at=now,
    )
    instruments = await add_harbour(session, harbour, locale)
    files = BandFiles(logo=harbour.logo)
    try:
        await _fill_second_demo(session, harbour, instruments, demo, owner, now)
    except Exception:
        await files.delete()
        raise

    return SecondDemo(harbour, files)


async def _fill_second_demo(
    session: AsyncSession,
    harbour: Fanfare,
    instruments: dict[InstrumentKind, Instrument],
    demo: Fanfare,
    owner: User,
    now: datetime,
) -> None:
    """Add the musicians and the events of a demo band's second band."""
    texts = TEXTS[recipient_locale(owner)]
    owner_musician = join(
        session, harbour, owner, instruments[K.TRUMPET], MusicianRole.MEMBER
    )
    players = [owner_musician] + [
        join(session, harbour, user, instruments[kind], MusicianRole.MEMBER)
        for user, kind in await _demo_players(session, demo, (K.TRUMPET, K.SOUSAPHONE))
    ]
    await session.flush()

    anchors = _clash_anchors(await _upcoming_events(session, demo, now))
    events: list[tuple[Event, AttendanceStatus | None]] = []
    if anchors:
        events.append((add_concert(session, harbour, texts, anchors[0]), None))

    if len(anchors) > 1:
        start, end = _same_day_slot(anchors[1])
        rehearsal = add_event(
            session, harbour, None, EventType.REHEARSAL, start, end, location=None
        )
        events.append((rehearsal, P))

    if len(anchors) > 2:
        start = anchors[2].start_date + timedelta(hours=1)
        rehearsal = add_event(
            session,
            harbour,
            None,
            EventType.REHEARSAL,
            start,
            start + timedelta(hours=2),
            location=None,
        )
        events.append((rehearsal, A))

    await session.flush()
    for event, status in events:
        _answer(session, event, players, [status] + [P] * (len(players) - 1))

    await session.flush()


async def demo_of(session: AsyncSession, user_id: UUID) -> Fanfare | None:
    """The demo band of an account, if it has one, without its second band."""
    result = await session.execute(
        select(Fanfare).where(
            col(Fanfare.demo_owner_id) == user_id,
            col(Fanfare.demo_parent_id).is_(None),
        )
    )
    return result.scalar_one_or_none()


async def second_demo_of(session: AsyncSession, demo: Fanfare) -> Fanfare | None:
    """The second band of a demo band, if it has one."""
    result = await session.execute(
        select(Fanfare).where(col(Fanfare.demo_parent_id) == demo.id)
    )
    return result.scalar_one_or_none()


def note_opened(fanfare: Fanfare, now: datetime) -> bool:
    """Note that the owner opened their demo band, at most once a day. Returns
    whether the band changed."""
    if not fanfare.is_demo:
        return False

    opened = fanfare.demo_opened_at
    if opened is not None and now - opened < timedelta(days=1):
        return False

    fanfare.demo_opened_at = now
    return True


def _unopened_since(now: datetime) -> tuple[Any, ...]:
    """The clauses of a demo band nobody opened for too long: neither it nor
    its second band."""
    cutoff = now - timedelta(days=settings.demo_lifetime_days)
    second = aliased(Fanfare)
    return (
        col(Fanfare.demo_owner_id).is_not(None),
        col(Fanfare.demo_parent_id).is_(None),
        col(Fanfare.demo_opened_at) < cutoff,
        ~exists().where(
            col(second.demo_parent_id) == Fanfare.id,
            col(second.demo_opened_at) >= cutoff,
        ),
    )


async def stale_demos(session: AsyncSession, now: datetime) -> list[Fanfare]:
    """The demo bands nobody opened for too long."""
    result = await session.execute(select(Fanfare).where(*_unopened_since(now)))
    return list(result.scalars().all())


async def _still_stale(session: AsyncSession, fanfare: Fanfare, now: datetime) -> bool:
    """Whether a demo band is still unopened, locking its row until the purge
    commits. The owner may have opened it, or its second band, since it was
    listed."""
    # The second band first: a visit to it that is not committed yet is waited
    # for, so the check below sees it.
    await session.execute(
        select(Fanfare.id)
        .where(col(Fanfare.demo_parent_id) == fanfare.id)
        .with_for_update()
    )
    result = await session.execute(
        select(Fanfare.id)
        .where(col(Fanfare.id) == fanfare.id, *_unopened_since(now))
        .with_for_update(of=Fanfare)
    )
    return result.first() is not None


async def purge_stale_demos(session: AsyncSession, now: datetime) -> int:
    """Delete the demo bands nobody opened for too long, and the made-up
    musicians of a demo band deleted some other way. Returns how many bands."""
    purged = 0
    for fanfare in await stale_demos(session, now):
        if await _still_stale(session, fanfare, now):
            await purge_fanfare(session, fanfare)
            purged += 1

    # A band deleted in the backoffice, or with its owner's account, leaves
    # its made-up musicians behind.
    avatars = await session.execute(
        delete(User)
        .where(
            col(User.demo_fanfare_id).is_not(None),
            col(User.demo_fanfare_id).not_in(select(Fanfare.id)),
        )
        .returning(col(User.avatar))
    )
    files = BandFiles(public=[name for name in avatars.scalars() if name])
    await session.commit()
    await files.delete()
    return purged
