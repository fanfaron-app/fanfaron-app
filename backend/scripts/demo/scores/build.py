#!/usr/bin/env python
"""Engrave the demo band's tunes: one PDF per tune and part.

Each tune gives its melody, written by hand, and its chords. The bass line, the
two backing lines and the drums follow from the chords and the metre. Needs
LilyPond. The PDFs land in `src/fanfaron/demo/scores/` and are committed, so
the demo band itself needs no LilyPond.

Usage: python scripts/demo/scores/build.py [--midi DIR]
"""

import argparse
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

HERE = Path(__file__).parent
PDF_DIR = HERE.parents[2] / "src" / "fanfaron" / "demo" / "scores"

LETTERS = "cdefgab"
NATURAL = {"c": 0, "d": 2, "e": 4, "f": 5, "g": 7, "a": 9, "b": 11}
# (letters up, semitones up) for each chord tone.
THIRD = {"": (2, 4), "7": (2, 4), "m": (2, 3), "m7": (2, 3)}
FIFTH = (4, 7)
SEVENTH = (6, 10)


@dataclass(frozen=True)
class Chord:
    """A chord held for some beats: LilyPond root, quality and length."""

    root: str
    quality: str
    beats: int


@dataclass(frozen=True)
class Tune:
    """A tune in concert pitch, B♭ major or a key near it."""

    slug: str
    title: str
    composer: str
    tempo: str
    key: str
    time: tuple[int, int]
    pickup: str | None
    melody: str
    chords: list[Chord]


def chords(text: str, beats_per_bar: int) -> list[Chord]:
    """Read "bes f:7 ees2 bes2:7 g:m" as chords: a bar each, or half a bar
    of 4/4 when the root ends with 2."""
    result = []
    for token in text.split():
        name, _, quality = token.partition(":")
        beats = beats_per_bar
        if name[-1].isdigit():
            if name[-1] != "2" or beats_per_bar != 4:
                raise ValueError(f"{token}: only half bars of 4/4 are supported")

            beats = 2
            name = name[:-1]

        result.append(Chord(name, quality, beats))

    return result


def midi(name: str) -> int:
    """Pitch class of a LilyPond note name such as "bes" or "fis"."""
    value = NATURAL[name[0]]
    rest = name[1:]
    while rest:
        if rest.startswith(("es", "s")) and not rest.startswith("is"):
            value -= 1
            rest = rest[2:] if rest.startswith("es") else rest[1:]
        else:
            value += 1
            rest = rest[2:]

    return value % 12


def spell(root: str, letters_up: int, semitones_up: int) -> str:
    """The note a given interval above a root, spelt on the right letter."""
    letter = LETTERS[(LETTERS.index(root[0]) + letters_up) % 7]
    offset = (midi(root) + semitones_up - NATURAL[letter]) % 12
    if offset > 6:
        offset -= 12

    return letter + ("is" * offset if offset > 0 else "es" * -offset)


def place(name: str, low: int) -> str:
    """The note with octave marks, at the first pitch at or above `low`.

    MIDI numbers: LilyPond's unmarked c is 48.
    """
    pitch = midi(name)
    octave = (low - pitch + 11) // 12
    absolute = pitch + 12 * octave
    marks = (absolute - absolute % 12 - 48) // 12
    if name in ("ces", "ceses"):
        marks += 1

    if name in ("bis", "bisis"):
        marks -= 1

    return name + ("'" * marks if marks > 0 else "," * -marks)


def tone(chord: Chord, role: str) -> str:
    """The note of a chord one line plays."""
    if role == "root":
        return chord.root

    if role == "fifth":
        return spell(chord.root, *FIFTH)

    if role == "colour" and chord.quality in ("7", "m7"):
        return spell(chord.root, *SEVENTH)

    return spell(chord.root, *THIRD[chord.quality])


def bass_line(tune: Tune) -> str:
    """Root and fifth on the strong beats."""
    bars = []
    for chord in tune.chords:
        root = place(chord.root, 41)
        if chord.beats == 4:
            bars.append(f"{root}2 {place(tone(chord, 'fifth'), 41)}2")
        elif chord.beats == 3:
            bars.append(f"{root}4 {place(tone(chord, 'fifth'), 41)}2")
        else:
            bars.append(f"{root}2")

    return " ".join(bars)


def backing_line(tune: Tune, role: str, low: int) -> str:
    """A chord tone on the off beats."""
    bars = []
    for chord in tune.chords:
        note = place(tone(chord, role), low)
        if chord.beats == 4:
            bars.append(f"r4 {note} r {note}")
        elif chord.beats == 3:
            bars.append(f"r4 {note} {note}")
        else:
            bars.append(f"r4 {note}")

    return " ".join(bars)


def groove(tune: Tune) -> str:
    """The drums: a two-beat street groove, or a waltz."""
    bars = []
    for chord in tune.chords:
        if chord.beats == 3:
            bars.append("<< { hh4 hh hh } \\\\ { bd4 sn sn } >>")
        elif chord.beats == 4:
            bars.append("<< { hh8 hh hh hh hh hh hh hh } \\\\ { bd4 sn bd sn } >>")
        else:
            bars.append("<< { hh8 hh hh hh } \\\\ { bd4 sn } >>")

    return " ".join(bars)


def pickup_rest(tune: Tune) -> str:
    """Rests for the pickup, in the lines that do not play it."""
    return f"\\partial {tune.pickup} r{tune.pickup} " if tune.pickup else ""


def source(tune: Tune) -> str:
    """The LilyPond file of a tune."""
    numerator, denominator = tune.time
    head = f"\\key {tune.key} \\major \\time {numerator}/{denominator}"
    harmonies = " ".join(
        f"{c.root}{({4: '1', 3: '2.', 2: '2'})[c.beats]}"
        + (f":{c.quality}" if c.quality else "")
        for c in tune.chords
    )
    pickup = pickup_rest(tune)
    chord_pickup = f"\\partial {tune.pickup} s{tune.pickup} " if tune.pickup else ""
    last = '\\bar "|."'
    return f"""\\version "2.26.0"

slug = "{tune.slug}"
tuneTitle = "{tune.title}"
tuneComposer = "{tune.composer}"
tuneTempo = {{ \\tempo {tune.tempo} }}

harmonies = \\chordmode {{ {chord_pickup}{harmonies} }}
melody = {{ {head} {tune.melody} {last} }}
backingHigh = {{ {head} {pickup}{backing_line(tune, "fifth", 53)} {last} }}
backingLow = {{ {head} {pickup}{backing_line(tune, "colour", 50)} {last} }}
bass = {{ {head} {pickup}{bass_line(tune)} {last} }}
groove = \\drummode {{ \\time {numerator}/{denominator} {pickup}{groove(tune)} {last} }}

\\include "parts.ily"
"""


def tune(
    slug: str,
    title: str,
    composer: str,
    tempo: str,
    time: tuple[int, int],
    pickup: str | None,
    melody: str,
    chord_text: str,
) -> Tune:
    """A tune in B♭ major."""
    return Tune(
        slug=slug,
        title=title,
        composer=composer,
        tempo=tempo,
        key="bes",
        time=time,
        pickup=pickup,
        melody=" ".join(melody.split()),
        chords=chords(chord_text, time[0]),
    )


SAINTS_BODY = """
f'1 | r4 bes d' ees' | f'1 | r4 bes d' ees' | f'2 d' | bes d' | c'1 |
r4 d' d' c' | bes2. bes4 | d'2 f'4 f' | ees'1~ | ees'4 d' ees' f' | d'2 bes |
c'1 |
"""
SAINTS_CHORDS = "bes bes bes bes bes bes f:7 f:7 bes bes:7 ees ees bes f:7"

AMAZING_BODY = """
bes2 d'8 bes | d'2 c'4 | bes2 g4 | f2 f4 | bes2 d'8 bes | d'2 c'8 d' |
f'2.~ | f'2 d'4 | f'4. d'8 f' d' | bes2 f4 | g4. bes8 bes g | f2 f4 |
bes2 d'8 bes | d'2 c'4 | bes2.~ |
"""
AMAZING_CHORDS = "bes bes ees bes bes bes f f bes bes g:m f:7 bes f:7 bes"

SUSANNA_VERSE = """
d'4 f' f'4. g'8 | f'4 d' bes4. c'8 | d'4 d' c' bes | c'2. bes8 c' |
d'4 f' f'4. g'8 | f'4 d' bes4. c'8 | d'4 d' c' c' |
"""
SUSANNA_CHORUS = """
ees'2 ees' | g'4 g'2 g'4 | f'4 f' d' bes | c'2. bes8 c' |
d'4 f' f'4. g'8 | f'4 d' bes4. c'8 | d'4 d' c' c' |
"""

JOY_THEME = """
d'4 d' ees' f' | f' ees' d' c' | bes bes c' d' | d'4. c'8 c'2 |
d'4 d' ees' f' | f' ees' d' c' | bes bes c' d' | c'4. bes8 bes2 |
c'4 c' d' bes | c' d'8 ees' d'4 bes | c' d'8 ees' d'4 c' | bes c' f2 |
d'4 d' ees' f' | f' ees' d' c' | bes bes c' d' | c'4. bes8 bes2 |
"""
JOY_CHORDS = (
    "bes f:7 bes f:7 bes f:7 bes f2:7 bes2 f:7 bes f:7 bes2 f2:7 bes f:7 bes f2:7 bes2"
)

JINGLE = """
d'4 d' d'2 | d'4 d' d'2 | d'4 f' bes4. c'8 | d'1 |
ees'4 ees' ees'4. ees'8 | ees'4 d' d' d'8 d' | d'4 c' c' d' | c'2 f' |
d'4 d' d'2 | d'4 d' d'2 | d'4 f' bes4. c'8 | d'1 |
ees'4 ees' ees' ees' | ees'4 d' d' d'8 d' | f'4 f' ees' c' | bes1 |
"""
JINGLE_CHORDS = "bes bes bes bes ees bes c:7 f:7 bes bes bes bes ees bes f:7 bes"

YANKEE = """
bes4 bes c' d' | bes d' c' f | bes bes c' d' | bes2 a |
bes4 bes c' d' | ees' d' c' bes | a f g a | bes2 bes |
g'4. a'8 g'4 f' | g' a' bes'2 | f'4. g'8 f'4 ees' | d'2 f' |
g'4. a'8 g'4 f' | g' a' bes' g' | f' bes' a' c'' | bes'2 bes' |
"""
YANKEE_CHORDS = (
    "bes bes bes bes2 f2:7 bes ees f:7 bes ees ees bes2 f2:7 bes ees ees f:7 bes"
)

TUNES = [
    tune(
        "when-the-saints",
        "When the Saints Go Marching In",
        "Trad.",
        '"Swing" 4 = 132',
        (4, 4),
        "2.",
        "bes4 d' ees' |" + SAINTS_BODY + "bes4 bes d' ees' |" + SAINTS_BODY + "bes1",
        f"{SAINTS_CHORDS} bes {SAINTS_CHORDS} bes",
    ),
    tune(
        "amazing-grace",
        "Amazing Grace",
        "Trad.",
        '"Slow" 4 = 66',
        (3, 4),
        "4",
        "f4 |" + AMAZING_BODY + "bes2 f4 |" + AMAZING_BODY + "bes2.",
        f"{AMAZING_CHORDS} bes {AMAZING_CHORDS} bes",
    ),
    tune(
        "oh-susanna",
        "Oh! Susanna",
        "Stephen Foster",
        '"Bright" 4 = 120',
        (4, 4),
        "4",
        "bes8 c' |"
        + SUSANNA_VERSE
        + "bes2. bes8 c' |"
        + SUSANNA_VERSE
        + "bes2. r4 |"
        + SUSANNA_CHORUS
        + "bes2. r4",
        "bes bes bes f:7 bes bes f:7 bes "
        "bes bes bes f:7 bes bes f:7 bes "
        "ees ees bes f:7 bes bes f:7 bes",
    ),
    tune(
        "ode-to-joy",
        "Ode to Joy",
        "Ludwig van Beethoven",
        '"Moderato" 4 = 112',
        (4, 4),
        None,
        JOY_THEME,
        JOY_CHORDS,
    ),
    tune(
        "jingle-bells",
        "Jingle Bells",
        "James Lord Pierpont",
        '"Allegro" 4 = 144',
        (4, 4),
        None,
        JINGLE + JINGLE,
        f"{JINGLE_CHORDS} {JINGLE_CHORDS}",
    ),
    tune(
        "yankee-doodle",
        "Yankee Doodle",
        "Trad.",
        '"March" 4 = 116',
        (4, 4),
        None,
        YANKEE,
        YANKEE_CHORDS,
    ),
]


def main() -> None:
    """Write each tune's LilyPond file and engrave it."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--midi", type=Path, help="also keep the MIDI files here")
    args = parser.parse_args()

    PDF_DIR.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory() as work:
        workdir = Path(work)
        shutil.copy(HERE / "parts.ily", workdir)
        for item in TUNES:
            (workdir / f"{item.slug}.ly").write_text(source(item))
            subprocess.run(
                [
                    "lilypond",
                    "-s",
                    "-dno-point-and-click",
                    "-o",
                    str(workdir),
                    f"{item.slug}.ly",
                ],
                cwd=workdir,
                check=True,
            )

        for pdf in workdir.glob("*.pdf"):
            shutil.copy(pdf, PDF_DIR)

        if args.midi:
            args.midi.mkdir(parents=True, exist_ok=True)
            for track in workdir.glob("*.mid*"):
                shutil.copy(track, args.midi)

    print(f"{len(list(PDF_DIR.glob('*.pdf')))} parts in {PDF_DIR}")


if __name__ == "__main__":
    main()
