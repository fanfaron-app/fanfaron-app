#!/usr/bin/env python
"""Seed the database with sample data."""

import asyncio
import mimetypes
import os
import re
import secrets
import unicodedata
from collections.abc import Callable
from datetime import UTC, date, datetime, time, timedelta
from functools import partial
from pathlib import Path
from random import Random
from uuid import UUID

import python_avatars as pa
from sqlalchemy.ext.asyncio import AsyncSession

from fanfaron.config import UPLOADS_DIR
from fanfaron.database import async_session
from fanfaron.i18n import system_locale
from fanfaron.models import (
    Activity,
    Announcement,
    Attendance,
    AttendanceStatus,
    Diet,
    Event,
    EventGroup,
    EventGroupOrganizer,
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
    NotificationPreference,  # noqa: F401 (mapper registration)
    Part,
    Piece,
    PieceArranger,
    PieceAttachment,
    Price,
    PushSubscription,  # noqa: F401 (mapper registration)
    Rhythm,
    Setlist,
    SetlistItem,
    User,
    generate_slug,
)
from fanfaron.models.instrument import instrument_label
from fanfaron.models.pupitre import DEFAULT_PUPITRES, Pupitre
from fanfaron.services import activity as activity_service
from fanfaron.services import filetype, images
from fanfaron.services.storage import private_files

# Locale for seeded display names: SEED_LOCALE env override, else the system locale.
SEED_LOCALE = os.environ.get("SEED_LOCALE") or system_locale()

# ── Fanfare short names ──────────────────────────────────────────────────

BC = "Les Pistons Pressés"
TD = "Turbo Cuivres 3000"
LT = "Los Pimientos"
LGB = "La Bande à Basile"
LDS = "Les Anchois Swing"
CB = "Contrebrass"
BB = "Odette Express"
TK = "BZBZ"

# ── Fanfares (name, tagline, logo_source_path | None) ─────────────

# Fictional bands, with no logo: a band adds its own from the app.
SAMPLE_FANFARES: list[tuple[str, str | None, Path | None]] = [
    (BC, "Fanfare au pas de course", None),
    (TD, "La fanfare qui pousse les décibels", None),
    (LT, "Cumbia de rue !", None),
    (LGB, "Disco de chantier", None),
    (LDS, "La fanfare qui sent la marée", None),
    (CB, "Fanfare de scène, big band de rue", None),
    (BB, None, None),
    (TK, None, None),
]

# ── Instruments ───────────────────────────────────────────────────────────

# (seed lookup key used by MUSICIANS_DATA / the hardcoded "trumpet", catalog kind).
# The generic "saxophone" maps to alto, the most common voice.
SAMPLE_INSTRUMENTS: list[tuple[str, InstrumentKind]] = [
    ("clarinet", InstrumentKind.CLARINET),
    ("trumpet", InstrumentKind.TRUMPET),
    ("saxophone", InstrumentKind.SAX_ALTO),
    ("tenor saxophone", InstrumentKind.SAX_TENOR),
    ("trombone", InstrumentKind.TROMBONE),
    ("tuba", InstrumentKind.TUBA),
    ("sousaphone", InstrumentKind.SOUSAPHONE),
    ("drums", InstrumentKind.DRUMS),
]

SAMPLE_PUPITRES = DEFAULT_PUPITRES

# ── Sheet music ───────────────────────────────────────────────────────────

# (title, composer) — a part is seeded for every fanfare instrument.
SAMPLE_PIECES: list[tuple[str, str]] = [
    ("Caravan", "Duke Ellington"),
    ("Sir Duke", "Stevie Wonder"),
    ("Pata Pata", "Miriam Makeba"),
    ("Seven Nation Army", "The White Stripes"),
    ("Zombie", "The Cranberries"),
]

# Durations in seconds. Zombie has none, so the setlists that list it show a
# total that leaves a tune out.
SAMPLE_DURATIONS: dict[str, int] = {
    "Caravan": 4 * 60 + 30,
    "Sir Duke": 3 * 60 + 50,
    "Pata Pata": 3 * 60 + 15,
    "Seven Nation Army": 4 * 60 + 5,
}

# ── Setlists ──────────────────────────────────────────────────────────────

# (name, [piece titles in order]) — "Live Set" reprises a tune to exercise the
# duplicate-position handling. Titles reference SAMPLE_PIECES.
SAMPLE_SETLISTS: list[tuple[str, list[str]]] = [
    ("Street Parade", ["Seven Nation Army", "Zombie", "Pata Pata"]),
    (
        "Full Concert",
        ["Caravan", "Sir Duke", "Pata Pata", "Zombie", "Seven Nation Army"],
    ),
    (
        "Live Set",
        ["Seven Nation Army", "Caravan", "Pata Pata", "Sir Duke", "Seven Nation Army"],
    ),
]


def _make_pdf(text: str) -> bytes:
    """Build a minimal valid one-page PDF showing a line of text."""
    escaped = text.replace("(", "\\(").replace(")", "\\)")
    stream = f"BT /F1 24 Tf 72 760 Td ({escaped}) Tj ET".encode("latin-1")
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] "
        b"/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>",
        b"<< /Length "
        + str(len(stream)).encode()
        + b" >>\nstream\n"
        + stream
        + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for i, obj in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += f"{i} 0 obj\n".encode() + obj + b"\nendobj\n"

    xref_pos = len(pdf)
    pdf += b"xref\n"
    pdf += f"0 {len(objects) + 1}\n".encode()
    pdf += b"0000000000 65535 f \n"
    for off in offsets:
        pdf += f"{off:010d} 00000 n \n".encode()

    pdf += f"trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\n".encode()
    pdf += f"startxref\n{xref_pos}\n%%EOF".encode()
    return bytes(pdf)


def _seed_part(
    session: AsyncSession,
    piece_id: UUID,
    title: str,
    label: str,
    part_instruments: list[Instrument],
) -> None:
    """Store a placeholder PDF and add a Part row to the session."""
    content = _make_pdf(f"{title} - {label}")
    filename = private_files.sync.save(
        content, f"piece-{piece_id}-{secrets.token_hex(4)}.pdf"
    )
    session.add(
        Part(
            piece_id=piece_id,
            filename=filename,
            original_name=f"{title} - {label}.pdf",
            content_type="application/pdf",
            size=len(content),
            label=label,
            instruments=part_instruments,
        )
    )


# Outside arrangers, so the library shows credits that point at nobody's
# profile alongside the ones that do.
OUTSIDE_ARRANGERS = ["Serge Karamasov", "Toshiko Akiyoshi"]


def _seed_arrangers(
    index: int, musicians: list[Musician], piece_id: UUID
) -> list[PieceArranger]:
    """Credit a piece, cycling through the shapes the library has to render.

    Every fourth piece goes uncredited, the one after it to an arranger from
    outside the band, and one in four to a pair — the rest to a single member.
    """
    if not musicians or index % 4 == 0:
        return []

    if index % 4 == 1:
        return [
            PieceArranger(
                piece_id=piece_id, position=0, name=OUTSIDE_ARRANGERS[index % 2]
            )
        ]

    members = [musicians[index % len(musicians)]]
    if index % 4 == 2 and len(musicians) > 1:
        members.append(musicians[(index + 1) % len(musicians)])

    return [
        PieceArranger(piece_id=piece_id, position=position, musician_id=musician.id)
        for position, musician in enumerate(members)
    ]


def _seed_attachment(
    session: AsyncSession,
    piece_id: UUID,
    original_name: str,
    content_type: str,
    data: bytes,
) -> None:
    """Store a placeholder attachment and add a PieceAttachment row."""
    ext = Path(original_name).suffix.lower()
    filename = private_files.sync.save(
        data, f"piece-{piece_id}-att-{secrets.token_hex(4)}{ext}"
    )
    session.add(
        PieceAttachment(
            piece_id=piece_id,
            filename=filename,
            original_name=original_name,
            content_type=content_type,
        )
    )


# ── Musicians (name, {fanfare: instrument_key}) ──────────────────────────

MUSICIANS_DATA: list[tuple[str, dict[str, str]]] = [
    # Pistons Pressés / Turbo Cuivres core
    ("Éloi", {BC: "sousaphone", TD: "sousaphone"}),
    ("Camille", {BC: "trumpet", TD: "trumpet"}),
    ("Anne", {BC: "trombone", TD: "trombone"}),
    ("Gaspard", {BC: "drums", TD: "drums"}),
    # Pistons Pressés / La Bande à Basile / Contrebrass
    ("Lucas", {BC: "trombone", LGB: "trombone", CB: "trombone"}),
    ("Léa", {BC: "trumpet", LGB: "trumpet", CB: "trumpet"}),
    ("Hugo", {BC: "trumpet", LGB: "trumpet", CB: "trumpet"}),
    # Pistons Pressés only
    ("Olive", {BC: "saxophone"}),
    # Odette Express
    ("Chloé", {BB: "drums"}),
    ("Louis", {BB: "trumpet"}),
    ("Inès", {BB: "sousaphone", LGB: "tuba"}),
    ("Max", {TD: "trumpet", BB: "trumpet"}),
    ("Julie", {TD: "clarinet", BB: "trombone"}),
    ("Hélène", {BB: "trumpet", LGB: "tuba"}),
    ("Mathilde", {BB: "trombone"}),
    ("Biscotte 🍪", {BB: "saxophone"}),
    ("Jules", {BB: "saxophone"}),
    ("Zoé", {BB: "saxophone"}),
    ("Manu", {BB: "trombone"}),
    ("Kristel", {BB: "trombone"}),
    # Multi-fanfare
    ("François", {LGB: "saxophone", TK: "saxophone", LT: "saxophone"}),
    ("Arthur", {BB: "drums", LGB: "drums"}),
    # Turbo Cuivres 3000
    ("Paul", {TD: "sousaphone"}),
    ("Bigoudi", {TD: "sousaphone"}),
    ("Lina", {TD: "clarinet"}),
    ("Gabriel", {TD: "tuba"}),
    ("Jade", {TD: "trumpet"}),
    ("Raphaël", {TD: "trumpet"}),
    ("Sacha", {TD: "trumpet"}),
    ("Paul", {TD: "clarinet"}),
    ("Louise", {TD: "trombone", LDS: "trombone"}),
    ("Adam", {TD: "trombone", LDS: "trombone"}),
    ("Emma", {TD: "trombone"}),
    ("Tartiflette 🧀", {TD: "trombone"}),
    ("Ninon", {TD: "saxophone"}),
    ("Basile", {TD: "saxophone"}),
    ("Margaux", {TD: "saxophone"}),
    ("Étienne", {TD: "saxophone"}),
    ("Nanie", {TD: "clarinet"}),
    ("Tom", {TD: "tuba"}),
    ("Pompon", {TD: "clarinet", TK: "clarinet"}),
    ("Lou", {TD: "saxophone"}),
    ("Victor", {TD: "tuba"}),
    ("Mila", {TD: "trumpet"}),
    ("Freddy", {TD: "trumpet"}),
    ("Capucine", {TD: "sousaphone"}),
    ("Clément", {TD: "trombone"}),
    ("Moustache 🥸", {TD: "tuba"}),
    ("Noé", {TD: "saxophone", TK: "saxophone"}),
    ("Michel", {TD: "saxophone", LDS: "saxophone"}),
    # Los Pimientos — clarinettes
    ("Tatie", {LT: "tuba", LDS: "tuba"}),
    ("Rémi", {LT: "clarinet"}),
    ("Quentin", {LT: "clarinet"}),
    ("Christelle", {LT: "clarinet"}),
    ("Patapouf 🐻", {LT: "clarinet"}),
    # Los Pimientos — sax
    ("Hector", {LT: "saxophone"}),
    ("Jiraf", {LT: "saxophone"}),
    ("Léonie", {LT: "saxophone"}),
    ("Ernest", {LT: "saxophone"}),
    ("Théo", {LT: "saxophone"}),
    ("Eloïse", {LT: "saxophone"}),
    ("Saxofolie 🎷", {LT: "saxophone"}),
    # Los Pimientos — sax ténor
    ("Pancake 🥞", {LT: "tenor saxophone"}),
    ("Oscar", {LT: "tenor saxophone"}),
    # Los Pimientos — trompettes
    ("Bourdon 🐝", {LT: "trumpet"}),
    ("Manon", {LT: "trumpet"}),
    ("Tirelire 🐖", {LT: "trumpet"}),
    ("Pégase ⚡", {LT: "trumpet"}),
    ("Ambre", {LT: "trumpet"}),
    ("Gédéon 🧙‍♂️", {LT: "trumpet"}),
    ("Teddy", {LT: "trumpet"}),
    ("Bibop", {LT: "trumpet"}),
    ("Crabe 🦀", {LT: "trumpet"}),
    # Los Pimientos — trombones
    ("Gruyère 🧀", {LT: "trombone"}),
    ("Ugo", {LT: "trombone"}),
    ("Romane 🐷", {LT: "trombone"}),
    ("Jérémie", {LT: "trombone"}),
    ("Alexandra", {LT: "trombone"}),
    ("Moissonneuse 🚜", {LT: "trombone"}),
    # Los Pimientos — tuba
    ("Canard 🦆🦆", {LT: "tuba"}),
    # Los Pimientos — souba
    ("Flash 📸", {LT: "sousaphone"}),
    ("Roulette", {LT: "sousaphone"}),
    ("Corsaire 5 🍻", {LT: "sousaphone"}),
    ("Olivier", {LT: "sousaphone", TK: "sousaphone"}),
    # Los Pimientos — batteurs
    ("Emmental 🧀", {LT: "drums"}),
    ("Orage 😡", {LT: "drums"}),
    ("Abracadabra 🪄", {LT: "drums"}),
    ("Simoooon", {LT: "drums"}),
    # La Bande à Basile / Contrebrass
    ("Nestor", {LGB: "tuba", CB: "trombone"}),
    ("Diabolo", {LGB: "saxophone", CB: "trombone"}),
    # La Bande à Basile specific
    ("Cancan 🦆", {LGB: "tuba"}),
    ("Volcan 🌋", {LGB: "tuba"}),
    ("Tamtam 🥁", {LGB: "sousaphone"}),
    ("S.O.S (ça se dit sauce)", {LGB: "clarinet"}),
    ("Thibault", {LGB: "trumpet", LDS: "trumpet"}),
    ("Cocotte", {LGB: "trombone", LDS: "trombone"}),
    ("Anna", {LGB: "trombone", LDS: "trombone"}),
    ("Émelyne", {LGB: "sousaphone"}),
    ("Zaza", {LGB: "tuba"}),
    ("May", {LGB: "trombone"}),
    # Les Anchois Swing specific
    ("Anaïs", {LDS: "trumpet"}),
    ("Vinz", {LDS: "sousaphone"}),
    ("Ophel", {LDS: "trombone"}),
    ("Trompinette", {LDS: "sousaphone"}),
    # Pistons Pressés / La Bande à Basile
    ("Bidule", {BC: "clarinet", LGB: "clarinet"}),
    ("La Plume", {BC: "tuba", LGB: "tuba"}),
    # Contrebrass specific
    ("Vianney", {CB: "saxophone"}),
    ("Fred", {CB: "saxophone"}),
    ("Alice", {CB: "saxophone"}),
    ("Brique", {CB: "saxophone"}),
    ("Barnabé", {CB: "saxophone"}),
    ("Fanny", {CB: "drums"}),
]

# ── Event templates ───────────────────────────────────────────────────────

GIG_TEMPLATES = [
    ("Street Show", 3, "Busking"),
    ("Town Festival", 5, "Volunteer"),
    ("Private Gig", 4, "Contract"),
    ("Corporate Event", 3, "Contract"),
    ("Charity Parade", 4, "Volunteer"),
]

# ── Rehearsal locations ──────────────────────────────────────────────────

REHEARSAL_LOCATIONS: dict[str, str | None] = {
    BC: "Salle des fêtes, 12 rue des Lilas, Villeneuve",
    TD: "Maison des associations, Villeneuve",
    BB: "Salle des fêtes, 12 rue des Lilas, Villeneuve",
    LGB: "Hangar du port",
    LT: "Gymnase du collège",
    CB: "Sur un yacht",
}

EVENT_LOCATIONS = [
    "Community Hall",
    "School Gym",
    "Town Square",
    "Market Square",
    "Central Park",
    "Downtown",
    "Music Room",
    "Riverside Park",
    "Convention Center",
    "City Hotel",
    "Main Boulevard",
    "Waterfront",
]

# Free-text fields carry what members type by hand — a link, an address, a
# number to call — which the app turns into links when it displays them. The
# numbers below sit in the ranges the ARCEP reserves for fiction (06 39 98 xx xx
# and 01 99 00 xx xx), so a demo database never dials a real person.
EVENT_NOTES = [
    "Meeting point is the **north entrance**, not the main one. "
    "Map and access: https://example.org/venues/north-gate",
    "Parking is tight this year — carpool if you can. "
    "Full brief on www.example.org/brief",
    "Two 30-minute sets, one hour apart. Questions to booking@example.org.",
]

EVENT_PRIVATE_NOTES = [
    "Venue contact: Marie, 06 39 98 12 34. Ask for her at the stage door.",
    "Sound engineer on site: 01 99 00 45 67, or tech@example.org if no answer.",
    "Backstage code 1234. Festival emergency line: +33 6 39 98 76 54.",
]

ATTENDANCE_COMMENTS = [
    "Running late — reach me on 06 39 98 24 68 if the plan changes.",
    "I can drive four people, write to carpool@example.org.",
    "Leaving right after the second set, sorry!",
    "Bringing the spare snare. Gear list: https://example.org/gear",
]

SAMPLE_ANNOUNCEMENTS = [
    (
        "Welcome!",
        "Welcome to the band! We're thrilled to have you on board.\n\n"
        "Here are a few things to get you started:\n"
        "- Check the **event calendar** for upcoming gigs and rehearsals\n"
        "- Make sure your contact info is up to date in your profile\n"
        "- Don't hesitate to reach out to any board member if you have questions\n\n"
        "Looking forward to making music together!",
    ),
    (
        None,
        "Heads up — the rehearsal location **might change next week** due to "
        "maintenance work at the community center. We're looking into alternatives "
        "and will confirm by Wednesday at the latest.\n\n"
        "In the meantime, please make sure you've marked your availability for "
        "next Thursday's rehearsal.",
    ),
    (
        "Uniform update",
        "Great news — the new **t-shirts** are finally in! We went with the navy "
        "blue design that won the vote last month.\n\n"
        "Pick yours up at the next rehearsal. Available sizes:\n"
        "- S, M, L, XL, XXL\n"
        "- Women's cut: S, M, L\n\n"
        "Price is **15€** per shirt (at cost). Please bring exact change if possible. "
        "If you can't make it to rehearsal, let Marie know on 06 39 98 12 34 and "
        "she'll set one aside.",
    ),
    (
        None,
        "Quick reminder for outdoor gigs: please **bring your own water bottles**. "
        "We won't have a cooler this time. Also, sunscreen is a good idea — last "
        "year's sunburns were legendary for all the wrong reasons.",
    ),
    (
        "Sheet music — new arrangements",
        "Three new arrangements are now available on the shared drive "
        "(https://example.org/scores):\n\n"
        "1. **Bella Ciao** — arr. Thomas (medium difficulty)\n"
        "2. **When the Saints** — arr. Julie (easy, great for parades)\n"
        "3. **Libertango** — arr. Marc (advanced, concert piece)\n\n"
        "Please download and print your parts before next rehearsal. We'll start "
        "sight-reading Bella Ciao on Thursday.\n\n"
        "If you spot any errors in the parts, let Thomas know directly.",
    ),
    (
        None,
        "Reminder: next rehearsal is at the usual place, **8pm sharp**. We've been "
        "starting late too often — please aim to arrive by 7:45 so we can tune up "
        "and be ready to go at 8.",
    ),
    (
        "Summer schedule",
        "As discussed at the last AGM, we're switching to a **lighter schedule** "
        "for July and August:\n\n"
        "- **July**: rehearsals every other Thursday (3rd, 17th, 31st)\n"
        "- **August**: no rehearsals (summer break)\n"
        "- **September 4th**: back to weekly rehearsals\n\n"
        "We still have two gigs during summer (Bastille Day and the lake festival), "
        "so please keep those dates free even if you're on holiday.\n\n"
        "Enjoy the break — you've earned it after a great season!",
    ),
    (
        None,
        "We're looking for **2-3 volunteers** to help with the sound system setup "
        "at the Riverside gig next Saturday. Setup starts at 2pm, gig is at 5pm. "
        "Free drinks and pizza for helpers! Drop a comment here, or call Thomas "
        "on 06 39 98 55 41.",
    ),
    (
        "Treasurer report — Q3",
        "Quick financial update from the board meeting:\n\n"
        "- **Current balance**: 2,340€\n"
        "- **Annual fees**: 78% collected — if you haven't paid yet, please do so "
        "by end of month. You can pay by bank transfer or cash to the treasurer.\n"
        "- **Upcoming expenses**: new music stands (≈300€), insurance renewal (≈180€)\n\n"
        "We're in good shape overall. Full detailed report will be presented at the "
        "AGM in April. Questions? Ask Sophie at rehearsal, or write to "
        "treasurer@example.org.",
    ),
    (
        None,
        "What a turnout last weekend! **42 musicians** on stage for the street "
        "parade — that might be our best showing ever. Special thanks to everyone "
        "who came despite the rain. The crowd loved it, and the mayor even asked "
        "if we'd play at the Christmas market too.",
    ),
    (
        "New members",
        "Please welcome our three new trumpet players!\n\n"
        "- **Lucas** — played in his school band for 5 years, just moved to town\n"
        "- **Amélie** — conservatory background, also plays flugelhorn\n"
        "- **David** — returning after a 3-year break, glad to be back!\n\n"
        "Take a moment to say hi at the next rehearsal and help them feel at home. "
        "Remember how intimidating the first few weeks can be!",
    ),
    (
        None,
        "Lost & found: someone left a **Denis Wick straight mute** at last "
        "rehearsal. It's currently in the storage room on the shelf next to the "
        "tubas. If it's yours, please grab it before it joins the collection of "
        "unclaimed mutes from 2019.",
    ),
    (
        "Parade route update",
        "The parade route for the National Day celebration has been updated by the "
        "city. Key changes:\n\n"
        "- **Start point** moved to Place de la Mairie (instead of the church)\n"
        "- Route is now **1.8km** instead of 2.5km (good news for sousaphones!)\n"
        "- We'll pass by the main stage twice\n\n"
        "Assembly at **9:30am**, parade starts at 10:00am sharp. Wear the full "
        "uniform (blue shirt + white trousers). Music stands will NOT be available "
        "— make sure you know your parts by heart or use lyre clips.\n\n"
        "Check the event page for the detailed map.",
    ),
    (
        None,
        "Carpooling for the festival this Saturday! We have **3 cars** with space:\n\n"
        "- Pierre: 3 seats, leaving from city center at 1pm\n"
        "- Nathalie: 2 seats, leaving from the north side at 12:30pm\n"
        "- Jacques: 4 seats (and a trailer for the big instruments), leaving at noon\n\n"
        "Reply here or message them directly if you need a ride.",
    ),
    (
        "Photo gallery from the street show",
        "Photos from Saturday's street show are up on the shared album! Huge thanks "
        "to **Cécile** for being our photographer once again.\n\n"
        "Some highlights:\n"
        "- 127 photos in total\n"
        "- Great shots of the drum section solo\n"
        "- The group photo came out really well this time\n\n"
        "Feel free to download and share on your socials — just credit the band "
        "account if you post publicly. If you want any photo removed, let Cécile know.",
    ),
    (
        None,
        "Board meeting next **Monday at 7pm** at the usual café. Agenda includes "
        "budget review, festival planning, and the instrument purchase proposal. "
        "All members are welcome to attend — it's not just for the board!",
    ),
    (
        "Insurance cards renewed",
        "Insurance cards for this year have been renewed. **Please collect yours at "
        "the next rehearsal** — Sophie will have them at the sign-in table.\n\n"
        "Important: you need to carry your card at every gig. It covers:\n"
        "- Personal injury during band activities\n"
        "- Third-party liability\n"
        "- Instrument damage (up to 3,000€ per instrument)\n\n"
        "If you have a particularly valuable instrument, consider additional "
        "personal coverage.",
    ),
    (
        None,
        "Confirmed! The **mayor's office** has given us the 2pm slot for Bastille "
        "Day on the main stage. That's the prime spot right before the fireworks. "
        "We'll play a 45-minute set — repertoire TBD at next rehearsal.\n\n"
        "This is a big one, let's make it count!",
    ),
    (
        "Instrument storage rules",
        "A few reminders about the storage room, following last week's incident:\n\n"
        "- **Never leave instruments overnight** unless they're in a locked case\n"
        "- The room is not climate-controlled — don't store wooden instruments "
        "there long-term\n"
        "- Label your cases clearly with your name\n"
        "- Report any damage or issues to the board immediately\n\n"
        "We had a trombone slide bent because it was left out of its case. "
        "Let's all be more careful.",
    ),
    (
        None,
        "We've been asked to play an **extra gig on March 15th** — a charity event "
        "at the community center. It would be a short 30-minute set, afternoon "
        "slot. Who's available? We need at least 15 musicians to confirm for it "
        "to work.\n\n"
        "Check the event and mark your attendance!",
    ),
    (
        "Annual General Meeting",
        "The **Annual General Meeting** is scheduled for **April 10th at 7pm** at "
        "the community center (room B).\n\n"
        "Agenda:\n"
        "1. President's report on the past year\n"
        "2. Treasurer's financial report\n"
        "3. Vote on the proposed budget for next year\n"
        "4. Board elections (3 seats up for renewal)\n"
        "5. Open discussion\n\n"
        "Your attendance is important — we need a quorum of 50% to validate votes. "
        "If you can't attend, please send a proxy to another member.\n\n"
        "Light refreshments will be served after the meeting.",
    ),
    (
        None,
        "Carnival is coming up and we need **two more sousaphones**! If you have "
        "one collecting dust at home or know someone who could lend us one for the "
        "weekend, please reach out to Philippe. We'll take good care of them, "
        "promise.",
    ),
    (
        "Free brass workshop",
        "The conservatory is offering a **free brass workshop** next month, open "
        "to amateur musicians.\n\n"
        "Details:\n"
        "- **Date**: Saturday, November 12th, 10am–4pm\n"
        "- **Location**: Conservatory, room 201\n"
        "- **Topics**: breathing techniques, warm-up routines, ensemble playing\n"
        "- **Instructor**: Prof. Martin (principal trumpet at the city orchestra)\n\n"
        "Spots are limited to 30 participants. Sign up by emailing the conservatory "
        "directly. Highly recommended, especially for newer players!",
    ),
    (
        None,
        "Festival weekend is coming up fast! Please **update your availability** on "
        "the event page by Friday so we can plan the setlist and seating. We need "
        "to know exact numbers for the stage layout. No last-minute surprises "
        "please!",
    ),
    (
        "Merch available!",
        "New merch is in stock! Available at rehearsal or order from Marie:\n\n"
        "- **Stickers** (vinyl, weatherproof): 2€\n"
        "- **Patches** (embroidered, iron-on): 3€\n"
        "- **Tote bags**: 8€\n"
        "- **Mugs**: 10€\n\n"
        "All profits go to the instrument repair fund. They also make great gifts "
        "for friends and family who keep asking what this 'fanfare thing' is all "
        "about.",
    ),
    (
        None,
        "The **recording session** last Sunday went great! We got clean takes of "
        "all 8 pieces in just 5 hours — a new record for us. Huge thanks to "
        "Julien for the sound engineering.\n\n"
        "Mixing should take about 2-3 weeks. We'll share previews as soon as "
        "they're ready. The plan is to release the EP before the Christmas market.",
    ),
    (
        "New website is live!",
        "After months of work, our **new website** is finally live! Check it out "
        "and share it with friends, family, and anyone who might want to join.\n\n"
        "What's new:\n"
        "- Modern design, works great on mobile\n"
        "- Upcoming events calendar\n"
        "- Photo and video gallery\n"
        "- Contact form for booking requests\n"
        "- 'Join us' page for recruiting new members\n\n"
        "Big thanks to Alex for building it. If you spot any typos or broken links, "
        "let him know. And please share on your social media!",
    ),
    (
        None,
        "**Rehearsal cancelled this Thursday** due to emergency maintenance at the "
        "venue (burst pipe). We're looking into alternatives but it's too short "
        "notice to find another room. We'll resume next week as normal.\n\n"
        "Use the free evening to practice your parts for the festival!",
    ),
    (
        "End of year party",
        "It's that time of year again! The **end-of-year party** is on "
        "**December 20th starting at 7pm** at the community center.\n\n"
        "What to expect:\n"
        "- Potluck dinner — sign up for what you'll bring on the shared doc\n"
        "- Awards ceremony (best attendance, most improved, etc.)\n"
        "- Secret Santa — **10€ budget**, music-themed gifts encouraged\n"
        "- Jam session after dinner (bring your instrument if you want!)\n\n"
        "Partners and families are welcome! Please RSVP so we can plan the space.",
    ),
    (
        None,
        "Quick poll: several members have asked about adding a **Tuesday slot for "
        "extra rehearsals**, mainly for sectionals (small group practice by "
        "instrument). This would be optional, not mandatory.\n\n"
        "Would you be interested? We'd need at least 8-10 regulars to make it "
        "worth booking the room. Let the board know your thoughts!",
    ),
]

_P = AttendanceStatus.PRESENT
_A = AttendanceStatus.ABSENT
_M = AttendanceStatus.MAYBE


# ── Helpers ───────────────────────────────────────────────────────────────


def _email_slug(name: str) -> str:
    """Convert a display name to an email-safe slug."""
    nfkd = unicodedata.normalize("NFKD", name)
    ascii_name = nfkd.encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^a-zA-Z0-9 ]", "", ascii_name)
    return re.sub(r"\s+", ".", cleaned.strip().lower()) or "user"


def _generate_avatar(name: str, index: int) -> str:
    """Generate a random SVG avatar seeded by name."""
    import random

    random.seed(name)
    avatar = pa.Avatar.random(style=pa.AvatarStyle.CIRCLE)
    filename = f"avatar-seed-{index}.svg"
    (UPLOADS_DIR / filename).write_text(avatar.render())
    return filename


async def _copy_logo(source: Path, fanfare_slug: str) -> str | None:
    """Downscale a logo into the uploads directory, like an upload would.

    The originals in the personal image library run to several megabytes —
    7.9 MB for one of them — and copying them verbatim made the band list cost
    a dozen megabytes to display. Seeded data should weigh what real data
    weighs once the app has been through it.
    """
    if not source.exists():
        print(f"  Warning: logo not found at {source}")
        return None

    content, content_type = await images.downscale(
        source.read_bytes(),
        mimetypes.guess_type(source.name)[0] or "image/png",
        images.LOGO_MAX_EDGE,
    )
    filename = f"logo-{fanfare_slug}{filetype.extension_for(content_type)}"
    (UPLOADS_DIR / filename).write_bytes(content)
    return filename


EventTuple = tuple[str, datetime, datetime, str, str | None, str]

# Three years of past events, so the agenda has a long history to scroll back
# through. The future stays half a year ahead.
HISTORY_DAYS = 3 * 365


def _next_weekday(d: date, weekday: int) -> date:
    """Find the next occurrence of weekday on or after d."""
    return d + timedelta(days=(weekday - d.weekday()) % 7)


def _make_times(d: date, start_hour: int, end_hour: int) -> tuple[datetime, datetime]:
    """Build UTC-aware start/end datetimes, handling midnight crossover."""
    start = datetime(d.year, d.month, d.day, start_hour, tzinfo=UTC)
    if end_hour <= start_hour:
        end = datetime(d.year, d.month, d.day, end_hour, tzinfo=UTC) + timedelta(days=1)
    else:
        end = datetime(d.year, d.month, d.day, end_hour, tzinfo=UTC)

    return start, end


def _generate_rehearsals(
    fanfare_name: str, window_start: date, window_end: date
) -> list[tuple[str, datetime, datetime]]:
    """Generate rehearsal events based on real recurring schedules."""
    events: list[tuple[str, datetime, datetime]] = []

    if fanfare_name == BC:
        # Monthly: first Tuesday 20h-00h + Résimanche 11 days later 14h-20h
        d = window_start.replace(day=1)
        while d <= window_end:
            first_tue = _next_weekday(d, 1)
            if window_start <= first_tue <= window_end:
                start, end = _make_times(first_tue, 20, 0)
                events.append(("Rehearsal", start, end))
                resimanche = first_tue + timedelta(days=11)
                if resimanche <= window_end:
                    start, end = _make_times(resimanche, 14, 20)
                    events.append(("Résimanche", start, end))

            d = (d.replace(day=28) + timedelta(days=4)).replace(day=1)

    elif fanfare_name in (TD, BB):
        parity = 0 if fanfare_name == TD else 1
        d = _next_weekday(window_start, 3)  # Thursday
        while d <= window_end:
            if d.isocalendar()[1] % 2 == parity:
                start, end = _make_times(d, 20, 0)
                events.append(("Rehearsal", start, end))

            d += timedelta(weeks=1)

    elif fanfare_name == LGB:
        d = _next_weekday(window_start, 2)  # Wednesday
        while d <= window_end:
            start, end = _make_times(d, 20, 0)
            events.append(("Rehearsal", start, end))
            d += timedelta(weeks=1)

    elif fanfare_name == LT:
        d = _next_weekday(window_start, 1)  # Tuesday
        while d <= window_end:
            start, end = _make_times(d, 20, 0)
            events.append(("Rehearsal", start, end))
            d += timedelta(weeks=1)

    elif fanfare_name == CB:
        d = _next_weekday(window_start, 4)  # Friday
        while d <= window_end:
            start, end = _make_times(d, 20, 0)
            events.append(("Rehearsal", start, end))
            d += timedelta(weeks=1)

    return events


def _generate_gigs(rng: Random, now: datetime) -> list[EventTuple]:
    """Generate random non-rehearsal events."""
    events: list[EventTuple] = []

    for _ in range(rng.randint(25, 45)):
        name, dur, et = rng.choice(GIG_TEMPLATES)
        start = now + timedelta(days=-rng.randint(3, HISTORY_DAYS))
        end = start + timedelta(hours=dur)
        events.append((name, start, end, et, rng.choice(EVENT_LOCATIONS), "CONFIRMED"))

    for _ in range(rng.randint(4, 8)):
        name, dur, et = rng.choice(GIG_TEMPLATES)
        start = now + timedelta(days=rng.randint(3, 150))
        end = start + timedelta(hours=dur)
        loc = rng.choice(EVENT_LOCATIONS) if rng.random() > 0.2 else None
        status = rng.choice(["CONFIRMED", "CONFIRMED", "PENDING", "CANCELLED"])
        events.append((name, start, end, et, loc, status))

    return events


def _attendance_comment(rng: Random) -> str | None:
    """The occasional word a musician leaves along with their answer."""
    return rng.choice(ATTENDANCE_COMMENTS) if rng.random() < 0.12 else None


def _generate_random_events(rng: Random, now: datetime) -> list[EventTuple]:
    """Generate fully random events for fanfares without a known schedule."""
    all_templates = [("Rehearsal", 2, "Rehearsal")] + GIG_TEMPLATES
    events: list[EventTuple] = []

    for _ in range(rng.randint(60, 90)):
        name, dur, et = rng.choice(all_templates)
        start = now + timedelta(days=-rng.randint(3, HISTORY_DAYS))
        end = start + timedelta(hours=dur)
        events.append((name, start, end, et, rng.choice(EVENT_LOCATIONS), "CONFIRMED"))

    for _ in range(rng.randint(8, 15)):
        name, dur, et = rng.choice(all_templates)
        start = now + timedelta(days=rng.randint(3, 150))
        end = start + timedelta(hours=dur)
        loc = rng.choice(EVENT_LOCATIONS) if rng.random() > 0.2 else None
        status = rng.choice(["CONFIRMED", "CONFIRMED", "PENDING", "CANCELLED"])
        events.append((name, start, end, et, loc, status))

    events.sort(key=lambda e: e[1])
    return events


# ── Seeding functions ─────────────────────────────────────────────────────


# What a band's roster actually looks like on an order form: mostly omnivores,
# a handful who are not, and a few who never got round to answering. The blanks
# are the point — a dev database where everybody answered never shows the "not
# specified" counts the board reads to know who is left to chase.
SAMPLE_DIETS: list[Diet | None] = [
    Diet.OMNIVORE,
    Diet.OMNIVORE,
    Diet.OMNIVORE,
    Diet.VEGETARIAN,
    Diet.OMNIVORE,
    None,
    Diet.VEGAN,
    Diet.OMNIVORE,
    Diet.VEGETARIAN,
    None,
]

SAMPLE_GARMENTS: list[tuple[GarmentCut, GarmentSize] | None] = [
    (GarmentCut.UNISEX, GarmentSize.L),
    (GarmentCut.FITTED, GarmentSize.M),
    (GarmentCut.UNISEX, GarmentSize.XL),
    None,
    (GarmentCut.FITTED, GarmentSize.S),
    (GarmentCut.UNISEX, GarmentSize.M),
    (GarmentCut.UNISEX, GarmentSize.XXL),
    (GarmentCut.FITTED, GarmentSize.L),
    None,
    (GarmentCut.UNISEX, GarmentSize.XS),
]


async def create_prices(session: AsyncSession) -> None:
    """The prices of a subscription, to try billing with BILLING_LAUNCH_DATE
    and the fake Mollie. The same as in production."""
    for rhythm, amount_cents in ((Rhythm.MONTHLY, 600), (Rhythm.YEARLY, 7200)):
        session.add(
            Price(
                rhythm=rhythm, amount_cents=amount_cents, effective_on=date(2020, 1, 1)
            )
        )

    await session.commit()


async def create_users(session: AsyncSession) -> list[User]:
    """Create all users from MUSICIANS_DATA."""
    users: list[User] = []
    seen_slugs: dict[str, int] = {}

    for i, (name, _) in enumerate(MUSICIANS_DATA):
        slug = _email_slug(name)
        if slug in seen_slugs:
            seen_slugs[slug] += 1
            email = f"{slug}{seen_slugs[slug]}@example.com"
        else:
            seen_slugs[slug] = 1
            email = f"{slug}@example.com"

        phone = f"+336{i + 1:08d}"
        avatar = _generate_avatar(name, i)

        garment = SAMPLE_GARMENTS[i % len(SAMPLE_GARMENTS)]
        user = User(
            name=name,
            email=email,
            phone=phone,
            avatar=avatar,
            garment_cut=garment[0] if garment else None,
            garment_size=garment[1] if garment else None,
            diet=SAMPLE_DIETS[i % len(SAMPLE_DIETS)],
        )
        session.add(user)
        await session.commit()
        await session.refresh(user)
        users.append(user)
        print(f"Created user: {name} ({email})")

    return users


async def _seed_activities(
    session: AsyncSession,
    fanfare: Fanfare,
    musicians: list[Musician],
    events: list[Event],
    announcements: list[tuple[Announcement, Musician]],
    expenses: list[tuple[Expense, Musician]],
    pieces: list[Piece],
    now: datetime,
) -> None:
    """Reconstruct activity-feed entries from the seeded artifacts."""
    if not musicians:
        return

    board = musicians[0]

    # (created_at, thunk) — created in chronological order so the uuid7 primary
    # key (the feed cursor) stays aligned with the backdated timestamps.
    specs: list[tuple[datetime, Callable[[], Activity | None]]] = []

    for i, musician in enumerate(musicians):
        when = now - timedelta(days=90, hours=i)
        specs.append(
            (
                when,
                partial(
                    activity_service.record_member_joined,
                    session,
                    fanfare_id=fanfare.id,
                    musician_id=musician.id,
                    actor_id=musician.user_id,
                ),
            )
        )

    recent_events = [e for e in events if e.start_date >= now - timedelta(days=30)][:8]
    for i, event in enumerate(recent_events):
        specs.append(
            (
                now - timedelta(days=25, hours=i),
                partial(
                    activity_service.record_event_created,
                    session,
                    event=event,
                    actor_id=board.user_id,
                ),
            )
        )
        if event.confirmation_status == "CONFIRMED":
            specs.append(
                (
                    now - timedelta(days=20, hours=i),
                    partial(
                        activity_service.record_event_status_change,
                        session,
                        event=event,
                        actor_id=board.user_id,
                    ),
                )
            )

    # Whoever filed the piece, which is nobody in particular: the credits say
    # who arranged it, not who typed it in.
    for i, piece in enumerate(pieces):
        actor = musicians[i % len(musicians)]
        specs.append(
            (
                now - timedelta(days=18, hours=i),
                partial(
                    activity_service.record_piece_added,
                    session,
                    piece=piece,
                    actor_id=actor.user_id,
                ),
            )
        )

    for announcement, author in announcements:
        specs.append(
            (
                announcement.created_at,
                partial(
                    activity_service.record_announcement_published,
                    session,
                    announcement=announcement,
                    actor_id=author.user_id,
                ),
            )
        )

    for expense, owner in expenses:
        specs.append(
            (
                expense.created_at,
                partial(
                    activity_service.record_expense_submitted,
                    session,
                    expense=expense,
                    fanfare_id=fanfare.id,
                    actor_id=owner.user_id,
                ),
            )
        )
        if expense.status == ExpenseStatus.REIMBURSED:
            specs.append(
                (
                    expense.updated_at,
                    partial(
                        activity_service.record_expense_decision,
                        session,
                        expense=expense,
                        fanfare_id=fanfare.id,
                        actor_id=board.user_id,
                        owner_user_id=owner.user_id,
                    ),
                )
            )

    specs.sort(key=lambda spec: spec[0])
    for when, thunk in specs:
        activity = thunk()
        if activity is not None:
            activity.created_at = when

    await session.commit()


async def seed_fanfare(
    session: AsyncSession,
    name: str,
    tagline: str | None,
    logo_source: Path | None,
    users: list[User],
) -> None:
    """Seed a single fanfare with instruments, event types, musicians, events, and attendances."""
    slug = generate_slug(name)

    logo = None
    if logo_source:
        logo = await _copy_logo(logo_source, slug)

    fanfare = Fanfare(
        name=name,
        slug=slug,
        tagline=tagline,
        logo=logo,
    )
    session.add(fanfare)
    await session.commit()
    await session.refresh(fanfare)

    print(f"\nCreated fanfare: {fanfare.name} (slug={fanfare.slug})")

    # Expense categories: the default travel one, and meals at half.
    categories = [
        ExpenseCategory(
            fanfare_id=fanfare.id,
            name={"fr": "Déplacements"}.get(SEED_LOCALE, "Travel"),
            rate=100,
        ),
        ExpenseCategory(
            fanfare_id=fanfare.id,
            name={"fr": "Repas"}.get(SEED_LOCALE, "Meals"),
            rate=50,
        ),
    ]
    session.add_all(categories)
    await session.commit()

    # Instruments
    instruments: dict[str, Instrument] = {}
    kind_to_instrument: dict[str, Instrument] = {}
    for position, (key, kind) in enumerate(SAMPLE_INSTRUMENTS):
        instrument = Instrument(
            kind=kind.value,
            fanfare_id=fanfare.id,
            position=position,
        )
        session.add(instrument)
        await session.commit()
        await session.refresh(instrument)
        instruments[key] = instrument
        kind_to_instrument[kind.value] = instrument

    # Pupitres
    for kind, minimum_required in SAMPLE_PUPITRES:
        desk_instrument = kind_to_instrument.get(kind.value)
        if desk_instrument:
            pupitre = Pupitre(
                fanfare_id=fanfare.id,
                instrument_id=desk_instrument.id,
                minimum_required=minimum_required,
            )
            session.add(pupitre)

    await session.commit()

    # Musicians
    musicians: list[Musician] = []
    member_count = 0
    for user_idx, (_, memberships) in enumerate(MUSICIANS_DATA):
        if name not in memberships:
            continue

        instrument_key = memberships[name]
        played = instruments.get(instrument_key)
        musician = Musician(
            user_id=users[user_idx].id,
            fanfare_id=fanfare.id,
            primary_instrument_id=played.id if played else None,
            role=MusicianRole.BOARD if member_count < 3 else MusicianRole.MEMBER,
        )
        session.add(musician)
        await session.commit()
        await session.refresh(musician)
        musicians.append(musician)
        member_count += 1

    # A few former members per band stay on as guests: off the line-up, silent
    # by default, and only listed on the events they answered. The slice guard
    # matters — musicians[-0:] would turn the whole band into guests.
    guest_count = len(musicians) // 8
    guests = musicians[-guest_count:] if guest_count else []
    for guest in guests:
        guest.role = MusicianRole.GUEST
        session.add(guest)

    await session.commit()
    # The first of them is never called in, so the directory also shows a guest
    # who appears on no event at all.
    never_called = guests[0] if guests else None

    # Events
    rng = Random(name)
    now = datetime.now(UTC)
    created_events: list[Event] = []

    all_events: list[EventTuple]
    if name in (LDS, TK):
        all_events = _generate_random_events(rng, now)
    else:
        window_start = (now - timedelta(days=HISTORY_DAYS)).date()
        window_end = (now + timedelta(days=180)).date()
        rehearsals = _generate_rehearsals(name, window_start, window_end)
        rehearsal_loc = REHEARSAL_LOCATIONS.get(name)
        gigs = _generate_gigs(rng, now)
        all_events = [
            (evt_name, start, end, "Rehearsal", rehearsal_loc, "CONFIRMED")
            for evt_name, start, end in rehearsals
        ] + gigs
        all_events.sort(key=lambda e: e[1])

    for evt_name, start, end, et_name, location, conf_status in all_events:
        # A rehearsal in the usual room has nothing to say; a gig has a meeting
        # point and someone to call. The private note holds the contacts only
        # the board and the event's organizers get to read.
        is_gig = et_name != "Rehearsal"
        event = Event(
            name=evt_name,
            start_date=start,
            end_date=end,
            location=location,
            fanfare_id=fanfare.id,
            event_type=EventType(et_name.upper()),
            confirmation_status=conf_status,
            notes=rng.choice(EVENT_NOTES) if is_gig and rng.random() < 0.4 else None,
            private_notes=(
                rng.choice(EVENT_PRIVATE_NOTES)
                if is_gig and rng.random() < 0.5
                else None
            ),
        )
        session.add(event)
        await session.commit()
        await session.refresh(event)
        created_events.append(event)

    # Two all-day events: a market on one day and a weekend residency. Their
    # dates are days at 00:00 UTC.
    today = datetime.combine(now.date(), time.min, UTC)
    for evt_name, first_day, last_day, et_name in (
        ("Christmas Market", today + timedelta(days=12), None, "BUSKING"),
        (
            "Weekend Residency",
            today + timedelta(days=26),
            today + timedelta(days=28),
            "RESIDENCY",
        ),
    ):
        event = Event(
            name=evt_name,
            start_date=first_day,
            end_date=last_day,
            all_day=True,
            location=rng.choice(EVENT_LOCATIONS),
            fanfare_id=fanfare.id,
            event_type=EventType(et_name),
            confirmation_status="CONFIRMED",
        )
        session.add(event)
        await session.commit()
        await session.refresh(event)
        created_events.append(event)

    # Groups of events: a carnival weekend to come, run by a board member,
    # with notes and private notes; a tour cut by a change of month; and a
    # tour already played.
    month_ahead = (today.replace(day=1) + timedelta(days=62)).replace(day=1)
    for group_name, parts, notes, private_notes in (
        (
            "Spring Carnival",
            [
                ("Morning parade", today + timedelta(days=40, hours=10), 2),
                ("Evening concert", today + timedelta(days=40, hours=21), 2),
                ("Sunday serenade", today + timedelta(days=41, hours=11), 1),
            ],
            "Bus at **7 am** in front of the rehearsal room, back on Sunday "
            "around 6 pm. Bring the full costume for the concert.",
            "Fee: 1,800 euros for the weekend, deposit received.",
        ),
        (
            "Month-end Tour",
            [
                ("Tour: Lille", month_ahead - timedelta(days=1, hours=-20), 2),
                ("Tour: Ghent", month_ahead + timedelta(hours=20), 2),
            ],
            None,
            None,
        ),
        (
            "Summer Tour",
            [
                ("Tour: Rennes", today - timedelta(days=60, hours=-20), 2),
                ("Tour: Brest", today - timedelta(days=59, hours=-18), 2),
            ],
            "Thanks everyone, what a tour!",
            None,
        ),
    ):
        group = EventGroup(
            fanfare_id=fanfare.id,
            name=group_name,
            notes=notes,
            private_notes=private_notes,
        )
        session.add(group)
        await session.flush()
        for evt_name, start, hours in parts:
            event = Event(
                name=evt_name,
                start_date=start,
                end_date=start + timedelta(hours=hours),
                location=rng.choice(EVENT_LOCATIONS),
                fanfare_id=fanfare.id,
                event_type=EventType.CONTRACT,
                confirmation_status="CONFIRMED",
                group_id=group.id,
            )
            session.add(event)
            created_events.append(event)

        board = next((mu for mu in musicians if mu.is_board), None)
        if notes and board is not None:
            session.add(EventGroupOrganizer(group_id=group.id, musician_id=board.id))

        await session.commit()
        for event in created_events[-len(parts) :]:
            await session.refresh(event)

    # Attendance
    attendance_count = 0
    for event in created_events:
        is_past = event.start_date < now
        for musician in musicians:
            # Guests are asked rarely, but once asked they answer like anyone
            # else — mostly yes, sometimes no. Any answer puts them on the
            # roster; it is the silence that keeps them off it.
            if musician.role == MusicianRole.GUEST:
                if musician is not never_called and rng.random() < (
                    0.2 if is_past else 0.1
                ):
                    session.add(
                        Attendance(
                            event_id=event.id,
                            musician_id=musician.id,
                            status=rng.choices([_P, _A, _M], weights=[6, 2, 2])[0],
                        )
                    )
                    attendance_count += 1

                continue

            if is_past:
                if rng.random() < 0.8:
                    status = rng.choices([_P, _A, _M], weights=[7, 2, 1])[0]
                    session.add(
                        Attendance(
                            event_id=event.id,
                            musician_id=musician.id,
                            status=status,
                            comment=_attendance_comment(rng),
                        )
                    )
                    attendance_count += 1
            elif rng.random() < 0.4:
                status = rng.choices([_P, _A, _M], weights=[5, 2, 3])[0]
                session.add(
                    Attendance(
                        event_id=event.id,
                        musician_id=musician.id,
                        status=status,
                        comment=_attendance_comment(rng),
                    )
                )
                attendance_count += 1

    await session.commit()

    # Expenses
    expense_descriptions = [
        ("Gas", 3500, 4500, "Round trip to the venue, about 120 km."),
        ("Highway toll", 800, 1500, "A10 toll, both ways."),
        ("Parking", 300, 1200, "Paid parking near the venue."),
        (
            "Music sheets",
            1500,
            3000,
            "New arrangements ordered on https://example.org/shop — invoice "
            "forwarded to treasurer@example.org.",
        ),
        (
            "Instrument repair",
            5000,
            15000,
            "Valve replacement after the parade. The workshop takes cards, "
            "call 01 99 00 33 22 before dropping anything off.",
        ),
        ("Food & drinks", 1000, 2500, "Snacks for the section during the gig."),
        ("Train ticket", 2000, 6000, "Return TER ticket."),
    ]
    expense_count = 0
    created_expenses: list[tuple[Expense, Musician]] = []
    # Claims for the last half year only: older ones would bury the list.
    past_events = sorted(
        (e for e in created_events if now - timedelta(days=180) <= e.start_date < now),
        key=lambda e: e.start_date,
        reverse=True,
    )
    for index, event in enumerate(past_events):
        # Guarantee pending claims on the two most recent past events so the
        # board always has reimbursement requests to review; older events get
        # a random mix of history.
        if index < 2:
            n_expenses = rng.randint(1, 2)
            force_pending = True
        elif rng.random() < 0.3:
            n_expenses = rng.randint(1, 3)
            force_pending = False
        else:
            continue

        for _ in range(n_expenses):
            musician = rng.choice(musicians)
            _kind, min_amt, max_amt, note = rng.choice(expense_descriptions)
            amount = rng.randint(min_amt, max_amt)
            comment = note if rng.random() < 0.6 else None
            days_after = rng.randint(0, 7)
            created = min(event.start_date + timedelta(days=days_after), now)
            outcome = (
                "pending"
                if force_pending
                else rng.choices(["pending", "paid", "nothing"], weights=[4, 5, 1])[0]
            )
            expense_status = (
                ExpenseStatus.PENDING
                if outcome == "pending"
                else ExpenseStatus.REIMBURSED
            )
            reimbursed_amount = None
            board_note = None
            if outcome == "paid":
                reimbursed_amount = int(amount * rng.uniform(0.5, 1.0))
            elif outcome == "nothing":
                reimbursed_amount = 0
                board_note = "Missing receipt"

            decided = (
                None
                if expense_status == ExpenseStatus.PENDING
                else min(created + timedelta(days=rng.randint(1, 14)), now)
            )
            # Most claims have a category; some have none.
            category = rng.choice([None, *categories])
            expense = Expense(
                fanfare_id=event.fanfare_id,
                event_id=event.id,
                musician_id=musician.id,
                category_id=category.id if category else None,
                amount=amount,
                comment=comment,
                status=expense_status,
                reimbursed_amount=reimbursed_amount,
                board_note=board_note,
                decided_at=decided,
                created_at=created,
                updated_at=decided or created,
            )
            session.add(expense)
            created_expenses.append((expense, musician))
            expense_count += 1

    # Two purchases outside any event, one waiting and one paid back.
    no_event_claims = (
        [
            (
                musicians[1 % len(musicians)],
                1990,
                "Yearly fanfaron.app subscription.",
                5,
            ),
            (musicians[0], 4500, "Music stands for the brass section.", 40),
        ]
        if musicians
        else []
    )
    for musician, amount, comment, days_ago in no_event_claims:
        created = now - timedelta(days=days_ago)
        paid = days_ago > 30
        no_event_claim = Expense(
            fanfare_id=fanfare.id,
            event_id=None,
            spent_on=created.date(),
            musician_id=musician.id,
            category_id=categories[0].id if categories else None,
            amount=amount,
            comment=comment,
            status=ExpenseStatus.REIMBURSED if paid else ExpenseStatus.PENDING,
            reimbursed_amount=amount if paid else None,
            decided_at=created + timedelta(days=10) if paid else None,
            created_at=created,
            updated_at=created + timedelta(days=10) if paid else created,
        )
        session.add(no_event_claim)
        created_expenses.append((no_event_claim, musician))
        expense_count += 1

    await session.commit()

    # Event organizers
    board_musicians = musicians[:3]
    organizer_count = 0
    for event in created_events:
        n_organizers = rng.randint(1, min(2, len(board_musicians)))
        organizers = rng.sample(board_musicians, n_organizers)
        for m in organizers:
            session.add(EventOrganizer(event_id=event.id, musician_id=m.id))
            organizer_count += 1

    await session.commit()

    # Announcements
    created_announcements: list[tuple[Announcement, Musician]] = []
    if musicians:
        for i, (title, content) in enumerate(SAMPLE_ANNOUNCEMENTS):
            author = rng.choice(musicians[:3])
            days_ago = rng.randint(1, 180)
            # Offset created_at by index to avoid duplicate timestamps
            created = now - timedelta(days=days_ago, hours=i)
            announcement = Announcement(
                fanfare_id=fanfare.id,
                author_id=author.id,
                title=title,
                content=content,
                created_at=created,
                updated_at=created,
            )
            session.add(announcement)
            created_announcements.append((announcement, author))

    await session.commit()

    # Sheet music — one part per instrument so every pupitre has files
    piece_count = 0
    instrument_objs = list(instruments.values())
    trumpet = instruments.get("trumpet")
    pieces_by_title: dict[str, Piece] = {}
    for index, (title, composer) in enumerate(SAMPLE_PIECES):
        if not instrument_objs:
            break

        piece = Piece(
            fanfare_id=fanfare.id,
            title=title,
            composer=composer,
            duration_seconds=SAMPLE_DURATIONS.get(title),
        )
        piece.arrangers = _seed_arrangers(index, musicians, piece.id)
        session.add(piece)
        await session.flush()
        pieces_by_title[title] = piece
        for instrument in instrument_objs:
            label = instrument_label(InstrumentKind(instrument.kind), SEED_LOCALE)
            _seed_part(session, piece.id, title, label, [instrument])

        # An extra trumpet voice to show several parts for one instrument.
        if title == "Caravan" and trumpet:
            _seed_part(session, piece.id, title, "Trumpet 2", [trumpet])

        # Download-only extras common to the whole band: a conductor score in a
        # notation-software format and a reference recording.
        _seed_attachment(
            session,
            piece.id,
            f"{title} - Conductor.mscz",
            "application/octet-stream",
            f"MSCZ placeholder for {title}".encode(),
        )
        _seed_attachment(
            session,
            piece.id,
            f"{title} - Reference.mp3",
            "audio/mpeg",
            f"MP3 placeholder for {title}".encode(),
        )
        piece_count += 1

    await session.commit()

    # Setlists — reusable ordered tune lists, some attached to upcoming events.
    setlist_count = 0
    created_setlists: list[Setlist] = []
    for setlist_name, tune_titles in SAMPLE_SETLISTS:
        tunes = [pieces_by_title[t] for t in tune_titles if t in pieces_by_title]
        if not tunes:
            continue

        setlist = Setlist(fanfare_id=fanfare.id, name=setlist_name)
        session.add(setlist)
        await session.flush()
        for position, tune in enumerate(tunes):
            session.add(
                SetlistItem(setlist_id=setlist.id, piece_id=tune.id, position=position)
            )

        created_setlists.append(setlist)
        setlist_count += 1

    await session.commit()

    # Attach the first couple of setlists to a couple of upcoming events.
    upcoming_events = [e for e in created_events if e.start_date >= now]
    for event in upcoming_events[:2]:
        for position, setlist in enumerate(created_setlists[:2]):
            session.add(
                EventSetlist(
                    event_id=event.id, setlist_id=setlist.id, position=position
                )
            )

    await session.commit()

    await _seed_activities(
        session,
        fanfare,
        musicians,
        created_events,
        created_announcements,
        created_expenses,
        list(pieces_by_title.values()),
        now,
    )

    print(
        f"  {member_count} musicians, {len(created_events)} events, "
        f"{attendance_count} attendances, {organizer_count} organizers, "
        f"{expense_count} expenses, {piece_count} pieces, "
        f"{setlist_count} setlists"
    )


async def main() -> None:
    """Seed the database."""
    from fanfaron.database import engine, rebuild_schema

    async with engine.begin() as conn:
        await conn.run_sync(rebuild_schema)

    async with async_session() as session:
        await create_prices(session)
        users = await create_users(session)
        for fanfare_name, tagline, logo_source in SAMPLE_FANFARES:
            await seed_fanfare(session, fanfare_name, tagline, logo_source, users)

    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
