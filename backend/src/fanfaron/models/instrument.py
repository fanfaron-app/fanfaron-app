from typing import TYPE_CHECKING
from uuid import UUID, uuid7

from sqlalchemy import true
from sqlmodel import Field, Relationship

from fanfaron.i18n import Msg, system_locale
from fanfaron.models.base import InstrumentKind
from fanfaron.models.timestamps import TimestampMixin

if TYPE_CHECKING:
    from fanfaron.models.fanfare import Fanfare
    from fanfaron.models.musician import Musician
    from fanfaron.models.pupitre import Pupitre


# Localized display labels for the fixed instrument catalog. The frontend has its
# own paraglide copies; these serve server-generated content (admin, __str__).
INSTRUMENT_LABELS: dict[InstrumentKind, Msg] = {
    InstrumentKind.CLARINET: Msg("Clarinet"),
    InstrumentKind.FLUTE: Msg("Flute"),
    InstrumentKind.SAX_SOPRANO: Msg("Soprano saxophone"),
    InstrumentKind.SAX_ALTO: Msg("Alto saxophone"),
    InstrumentKind.SAX_TENOR: Msg("Tenor saxophone"),
    InstrumentKind.SAX_BARITONE: Msg("Baritone saxophone"),
    InstrumentKind.TRUMPET: Msg("Trumpet"),
    InstrumentKind.TROMBONE: Msg("Trombone"),
    InstrumentKind.BASS_TROMBONE: Msg("Bass trombone"),
    InstrumentKind.EUPHONIUM: Msg("Euphonium"),
    InstrumentKind.TUBA: Msg("Tuba"),
    InstrumentKind.SOUSAPHONE: Msg("Sousaphone"),
    InstrumentKind.BANJO: Msg("Banjo"),
    InstrumentKind.DOUBLE_BASS: Msg("Double bass"),
    InstrumentKind.ACCORDION: Msg("Accordion"),
    InstrumentKind.VOCALS: Msg("Vocals"),
    InstrumentKind.DRUMS: Msg("Drums"),
    InstrumentKind.BASS_DRUM: Msg("Bass drum"),
    InstrumentKind.SNARE_DRUM: Msg("Snare drum"),
    InstrumentKind.PERCUSSION: Msg("Percussion"),
    InstrumentKind.CONDUCTOR: Msg("Conductor"),
}

# The MusicXML standard sounds (sounds.xml, MusicXML 4.0) each kind stands for,
# as id prefixes: "brass.trumpet" covers "brass.trumpet.bflat" and the other
# written versions. A part read from a MusicXML or MuseScore file finds its
# instrument here. Bugle and cornet play the trumpet's part in a fanfare, and
# the baritone horn the euphonium's. An acoustic bass is the double bass played
# pizzicato. The conductor is no sound.
MUSICXML_SOUNDS: dict[InstrumentKind, tuple[str, ...]] = {
    InstrumentKind.CLARINET: ("wind.reed.clarinet",),
    InstrumentKind.FLUTE: ("wind.flutes.flute",),
    InstrumentKind.SAX_SOPRANO: ("wind.reed.saxophone.soprano",),
    InstrumentKind.SAX_ALTO: ("wind.reed.saxophone.alto",),
    InstrumentKind.SAX_TENOR: ("wind.reed.saxophone.tenor",),
    InstrumentKind.SAX_BARITONE: ("wind.reed.saxophone.baritone",),
    InstrumentKind.TRUMPET: ("brass.trumpet", "brass.cornet", "brass.flugelhorn"),
    InstrumentKind.TROMBONE: ("brass.trombone",),
    InstrumentKind.BASS_TROMBONE: ("brass.trombone.bass",),
    InstrumentKind.EUPHONIUM: ("brass.euphonium", "brass.baritone-horn"),
    InstrumentKind.TUBA: ("brass.tuba",),
    InstrumentKind.SOUSAPHONE: ("brass.sousaphone",),
    InstrumentKind.BANJO: ("pluck.banjo",),
    InstrumentKind.DOUBLE_BASS: ("strings.contrabass", "pluck.bass.acoustic"),
    InstrumentKind.ACCORDION: ("keyboard.accordion",),
    InstrumentKind.VOCALS: ("voice",),
    InstrumentKind.DRUMS: ("drum.group.set",),
    InstrumentKind.BASS_DRUM: ("drum.bass-drum",),
    InstrumentKind.SNARE_DRUM: ("drum.snare-drum",),
    InstrumentKind.PERCUSSION: ("drum.group",),
    InstrumentKind.CONDUCTOR: (),
}


# Kinds nobody plays: a band keeps sheet music for them, never a place on its
# line-up.
SCORE_ONLY_KINDS: frozenset[InstrumentKind] = frozenset({InstrumentKind.CONDUCTOR})

# The line-up of a band founded from the backoffice, in order. The app
# preselects the same kinds when a musician creates a band.
DEFAULT_INSTRUMENT_KINDS: tuple[InstrumentKind, ...] = (
    InstrumentKind.CLARINET,
    InstrumentKind.SAX_ALTO,
    InstrumentKind.TRUMPET,
    InstrumentKind.TROMBONE,
    InstrumentKind.TUBA,
    InstrumentKind.SOUSAPHONE,
    InstrumentKind.DRUMS,
)


def kind_for_musicxml_sound(sound: str) -> InstrumentKind | None:
    """The kind a MusicXML sound id stands for, by its longest known prefix."""
    best: tuple[int, InstrumentKind] | None = None
    for kind, prefixes in MUSICXML_SOUNDS.items():
        for prefix in prefixes:
            if sound != prefix and not sound.startswith(prefix + "."):
                continue

            if best is None or len(prefix) > best[0]:
                best = (len(prefix), kind)

    return best[1] if best else None


def instrument_label(kind: InstrumentKind, locale: str) -> str:
    """Localized display label for an instrument kind."""
    return INSTRUMENT_LABELS[kind].render(locale)


class Instrument(TimestampMixin, table=True):
    id: UUID = Field(default_factory=uuid7, primary_key=True)
    fanfare_id: UUID = Field(foreign_key="fanfare.id", index=True, ondelete="CASCADE")
    kind: str = Field(index=True)
    position: int = Field(default=0)
    # False for an instrument the band does not play but keeps sheet music for,
    # such as the conductor's score. It is added when a part is written for it,
    # and kept when the board takes it off the line-up with parts left. It has
    # no section, no minimum and no musician.
    on_line_up: bool = Field(default=True, sa_column_kwargs={"server_default": true()})

    fanfare: "Fanfare" = Relationship(back_populates="instruments")
    pupitres: list["Pupitre"] = Relationship(
        back_populates="instrument", sa_relationship_kwargs={"passive_deletes": True}
    )
    musicians: list["Musician"] = Relationship(
        back_populates="primary_instrument",
        sa_relationship_kwargs={
            "foreign_keys": "[Musician.primary_instrument_id]",
            "passive_deletes": True,
        },
    )

    def __str__(self) -> str:
        """The instrument label, in the server language."""
        return instrument_label(InstrumentKind(self.kind), system_locale())
