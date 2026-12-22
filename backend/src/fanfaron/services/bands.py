"""Founding a band: from the app by one of its musicians, or from the backoffice
for a board that does not include the operator."""

from dataclasses import dataclass, field
from datetime import datetime

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.backoffice_text import BackofficeError, backoffice_text
from fanfaron.config import settings
from fanfaron.errors import ApiError
from fanfaron.i18n import DEFAULT_LOCALE
from fanfaron.models import (
    Fanfare,
    InstrumentKind,
    MusicianRole,
    User,
    generate_slug,
)
from fanfaron.models.instrument import DEFAULT_INSTRUMENT_KINDS, Instrument
from fanfaron.models.pupitre import DEFAULT_PUPITRES, Pupitre
from fanfaron.services.cover import launched
from fanfaron.services.expense_categories import add_default_categories
from fanfaron.services.identifier import InvalidIdentifierError, normalize_identifier
from fanfaron.services.invitations import invite


def creation_open_to_all(now: datetime) -> bool:
    """Whether every account may found a band.

    Creation opens with billing. From then on, an account founds one free band
    at a time.
    """
    return settings.band_creation_open or launched(now)


def may_create_bands(user: User, now: datetime) -> bool:
    """Whether this account may found a band."""
    return creation_open_to_all(now) or user.can_create_bands


async def add_band(
    session: AsyncSession,
    fanfare: Fanfare,
    instruments: list[InstrumentKind] | None = None,
    locale: str = DEFAULT_LOCALE,
) -> Fanfare:
    """Add a new band with its instruments, their default pupitres and its
    default expense categories, named in `locale`.

    Flushed, not committed: the caller adds its own rows to the same commit.
    """
    session.add(fanfare)
    await session.flush()

    created: dict[str, Instrument] = {}
    for position, kind in enumerate(instruments or []):
        instrument = Instrument(
            kind=kind.value, fanfare_id=fanfare.id, position=position
        )
        session.add(instrument)
        created[kind.value] = instrument

    for kind, minimum_required in DEFAULT_PUPITRES:
        pupitre_instrument = created.get(kind.value)
        if pupitre_instrument:
            session.add(
                Pupitre(
                    fanfare_id=fanfare.id,
                    instrument_id=pupitre_instrument.id,
                    minimum_required=minimum_required,
                )
            )

    add_default_categories(session, fanfare.id, locale)
    return fanfare


class BoardContactsError(BackofficeError):
    """The contacts given for a board cannot all be used."""


def parse_board_contacts(text: str) -> list[str]:
    """Read one email or phone number per line, normalized and without repeats.

    Raises BoardContactsError naming every line that is not a valid contact,
    or when there is none.
    """
    contacts: list[str] = []
    invalid: list[str] = []
    for line in text.splitlines():
        value = line.strip()
        if not value:
            continue

        try:
            contacts.append(normalize_identifier(value))
        except InvalidIdentifierError:
            invalid.append(value)

    if invalid:
        raise BoardContactsError(
            backoffice_text("Not an email or phone number: %(contacts)s"),
            contacts=", ".join(invalid),
        )

    if not contacts:
        raise BoardContactsError(
            backoffice_text("Give at least one email or phone number.")
        )

    return list(dict.fromkeys(contacts))


@dataclass
class BoardInvitations:
    """Who was invited to a band's board, and who could not be."""

    fanfare: Fanfare
    invited: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    """Contact to the reason it failed."""


async def invite_board(
    session: AsyncSession,
    redis: Redis,
    fanfare: Fanfare,
    contacts: list[str],
    locale: str = DEFAULT_LOCALE,
) -> BoardInvitations:
    """Invite each contact to the band's board, carrying on past a failure.

    One unreachable person must not stop the others from being invited.
    """
    result = BoardInvitations(fanfare=fanfare)
    for contact in contacts:
        try:
            await invite(
                session, redis, fanfare, contact, MusicianRole.BOARD, locale=locale
            )
        except ApiError as exc:
            result.failed[contact] = exc.detail
        else:
            result.invited.append(contact)

    return result


async def found_band_for_board(
    session: AsyncSession,
    redis: Redis,
    *,
    name: str,
    contacts: list[str],
    locale: str = DEFAULT_LOCALE,
) -> BoardInvitations:
    """Create a band with nobody in it but its invited board.

    Used from the backoffice, so the operator founds the band without joining
    it. The band starts with the default instruments, which its board can
    change.
    """
    fanfare = await add_band(
        session,
        Fanfare(name=name, slug=generate_slug(name), shows_getting_started=True),
        list(DEFAULT_INSTRUMENT_KINDS),
        locale=locale,
    )
    await session.commit()
    result = await invite_board(session, redis, fanfare, contacts, locale)
    if not result.invited:
        # A band nobody was invited to has nobody to manage it: take it back.
        await session.delete(fanfare)
        await session.commit()
        reasons = "; ".join(f"{c}: {r}" for c, r in result.failed.items())
        raise BoardContactsError(
            backoffice_text(
                "No band was created, nobody could be invited. %(reasons)s"
            ),
            reasons=reasons,
        )

    return result
