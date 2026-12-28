from datetime import UTC, date, datetime, timedelta

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlmodel import select
from starlette.requests import Request

from fanfaron.admin import (
    ClientVersionAdmin,
    EventAdmin,
    FanfareAdmin,
    MusicianAdmin,
    OTPCodeAdmin,
    UserAdmin,
)
from fanfaron.config import settings
from fanfaron.main import app
from fanfaron.models import (
    Activity,
    ActivityType,
    BandCover,
    ClientVersion,
    CoverSource,
    Event,
    Musician,
    MusicianRole,
    OTPCode,
    User,
)
from fanfaron.team_time import PARIS
from tests.factories import (
    EventFactory,
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    OTPCodeFactory,
    PartFactory,
    PieceFactory,
    UserFactory,
)


@pytest.fixture
def now() -> datetime:
    """The time the test starts."""
    return datetime.now(UTC)


@pytest.fixture
async def session_maker(monkeypatch, db_session_maker):
    """Point the backoffice at the test's database and a fake Redis."""
    redis = fakeredis.aioredis.FakeRedis()

    async def fake_get_redis(_request):
        return redis

    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    monkeypatch.setattr("fanfaron.admin.get_redis", fake_get_redis)
    return db_session_maker


@pytest.fixture
async def client(session_maker):
    """A client of the backoffice."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


async def _add(session_maker, *rows):
    """Store the rows in the order given."""
    async with session_maker() as session:
        for row in rows:
            session.add(row)
            await session.flush()

        await session.commit()


def _seen(user, *, days, platform="pwa", build="1764000000000", native=None):
    """A build of the app the account ran some days ago."""
    seen_at = datetime.now(UTC) - timedelta(days=days)
    return ClientVersion(
        user_id=user.id,
        platform=platform,
        build=build,
        native_build=native,
        created_at=seen_at,
        updated_at=seen_at,
    )


async def test_an_empty_home_says_nothing_waits(client):
    """With nothing to do, one line says so, and the demo bands are counted
    while billing is not launched."""
    response = await client.get("/admin/")

    assert response.status_code == 200
    assert (
        "Nothing waiting in board invitations, new bands, accounts without a band, "
        "bands being deleted."
    ) in response.text
    assert "No app seen in 30 days." in response.text
    assert "Minimum build: none" in response.text
    assert "Demo bands" in response.text
    assert "Bands with cover" not in response.text
    assert "Search results" not in response.text
    assert "No band stores a file." in response.text


async def test_the_home_lists_what_waits_for_the_team(
    client, session_maker, monkeypatch, now
):
    """Board invitations, new bands, accounts without a band and bands being
    deleted, each with a way to act."""
    monkeypatch.setattr("fanfaron.config.settings.band_creation_open", False)
    empty = FanfareFactory(
        name="Tilleuls", shows_getting_started=True, created_at=now - timedelta(days=12)
    )
    running = FanfareFactory(
        name="Cuivres", shows_getting_started=True, created_at=now - timedelta(days=18)
    )
    moving = FanfareFactory(
        name="Port", shows_getting_started=True, created_at=now - timedelta(days=5)
    )
    going = FanfareFactory(name="Essai", deletion_requested_at=now - timedelta(days=10))
    invited = UserFactory(name="", email="ana@example.com")
    founder = UserFactory(name="Founder")
    mover = UserFactory(name="Mover")
    dominique = UserFactory(name="Dominique", created_at=now - timedelta(days=2))
    creator = UserFactory(name="Creator", can_create_bands=True)
    demo = FanfareFactory(name="Demo", demo_owner_id=dominique.id)
    await _add(
        session_maker,
        empty,
        running,
        moving,
        going,
        invited,
        founder,
        mover,
        dominique,
        creator,
        demo,
        InvitationFactory(
            user_id=invited.id,
            fanfare_id=empty.id,
            role=MusicianRole.BOARD,
            identifier="ana@example.com",
            created_at=now - timedelta(days=12),
        ),
        MusicianFactory(
            user_id=founder.id,
            fanfare_id=running.id,
            role=MusicianRole.BOARD,
        ),
        MusicianFactory(
            user_id=mover.id,
            fanfare_id=moving.id,
            role=MusicianRole.BOARD,
        ),
        Activity(
            fanfare_id=running.id,
            type=ActivityType.MEMBER_JOINED,
            payload={},
            created_at=now - timedelta(days=15),
        ),
        Activity(
            fanfare_id=moving.id,
            type=ActivityType.MEMBER_JOINED,
            payload={},
            created_at=now - timedelta(days=2),
        ),
        _seen(dominique, days=1),
        _seen(creator, days=1),
    )

    response = await client.get("/admin/")

    text = response.text
    assert "Board invitations waiting for more than 7 days" in text
    assert "Nobody on the board yet" in text
    assert "ana@example.com" in text
    assert "Board not joined yet" in text
    assert "Left: invitations, event, sheet music, announcement" in text
    assert '<span class="badge bg-yellow-lt">15 days ago</span>' in text
    assert '<span class="text-secondary">2 days ago</span>' in text
    assert '<span class="text-secondary">None</span>' in text
    assert "Band creation is closed" in text
    assert "Let them create bands" in text
    assert "Can create bands" in text
    assert "Opened" in text and "Not opened" in text
    assert "Bands being deleted" in text
    # Counted in Paris days from the page's own now, which is later than NOW:
    # 20 days most of the time, 21 when the purge falls past midnight in Paris.
    due = going.deletion_requested_at + timedelta(
        days=settings.fanfare_deletion_grace_days
    )
    days = (due.astimezone(PARIS).date() - datetime.now(PARIS).date()).days
    assert f"(in {days} days)" in text
    assert "Nothing waiting" not in text


async def test_the_home_lists_the_covers_once_billing_is_launched(
    client, session_maker, monkeypatch, now
):
    """Free months ending soon, read-only bands, and the bands with cover."""
    monkeypatch.setattr(
        "fanfaron.config.settings.billing_launch_date", date(2020, 1, 1)
    )
    await _add(
        session_maker,
        FanfareFactory(name="Ending", created_at=now - timedelta(days=170)),
        FanfareFactory(name="Old", created_at=now - timedelta(days=500)),
    )

    response = await client.get("/admin/")

    text = response.text
    assert "Cover ending within 30 days" in text
    assert "Free months" in text
    assert "Read-only bands" in text
    assert "Offer cover" in text
    assert "Bands with cover" in text
    assert "1 in free months, 1 read-only" in text
    assert "Demo bands" not in text


async def test_the_home_shows_an_offered_cover_ending(
    client, session_maker, monkeypatch, now
):
    """A band living on offered time says so, and nothing else waits."""
    monkeypatch.setattr(
        "fanfaron.config.settings.billing_launch_date", date(2020, 1, 1)
    )
    fanfare = FanfareFactory(name="Gifted", created_at=now - timedelta(days=400))
    await _add(
        session_maker,
        fanfare,
        BandCover(
            fanfare_id=fanfare.id,
            source=CoverSource.GIFT,
            starts_at=now - timedelta(days=20),
            ends_at=now + timedelta(days=10),
        ),
    )

    response = await client.get("/admin/")

    assert '<td class="text-secondary">Offered</td>' in response.text
    assert "read-only bands." in response.text


async def test_the_home_lists_the_builds_in_use(client, session_maker, monkeypatch):
    """Each build with its date, its native version, and whether the API
    refuses it."""
    monkeypatch.setattr("fanfaron.config.settings.min_client_build", 1763500000000)
    ana = UserFactory()
    await _add(
        session_maker,
        ana,
        _seen(ana, days=0),
        _seen(ana, days=3, platform="android", build="1763000000000", native="14"),
        _seen(ana, days=4, platform="other", build="dev"),
    )

    response = await client.get("/admin/")

    text = response.text
    assert "Minimum build: Nov 18, 2025, 22:06" in text
    assert "Nov 24, 2025, 17:00" in text
    assert "(native 14)" in text
    assert text.count("Refused") == 1
    assert ">today<" in text
    assert "dev" in text


async def test_the_home_searches_accounts_and_bands(client, session_maker):
    """The results list the matching accounts and bands, linked to their page."""
    ana = UserFactory(name="Ana", email="ana@example.com", phone="+33612345678")
    nameless = UserFactory(name="", email="anais@example.com")
    await _add(
        session_maker,
        ana,
        nameless,
        FanfareFactory(name="Anarchy Brass", slug="anarchy-brass"),
    )

    response = await client.get("/admin/", params={"q": "ana"})

    text = response.text
    assert "Search results for “ana”" in text
    assert "ana@example.com, +33612345678" in text
    assert "(no name yet)" in text
    assert "Anarchy Brass" in text
    assert "anarchy-brass" in text


async def test_a_search_without_match_says_so(client):
    """No account or band: the results say so."""
    response = await client.get("/admin/", params={"q": "nobody"})

    assert "No account or band matches." in response.text


async def test_the_login_codes_can_be_searched(session_maker):
    """The team finds the code of someone who cannot receive it."""
    await _add(
        session_maker,
        OTPCodeFactory(identifier="ana@example.com"),
        OTPCodeFactory(identifier="bob@example.com"),
    )
    query = OTPCodeAdmin().search_query(select(OTPCode), "ana@")

    async with session_maker() as session:
        codes = (await session.execute(query)).scalars().all()

    assert [code.identifier for code in codes] == ["ana@example.com"]


async def test_the_home_lists_the_last_builds_only(client, session_maker):
    """Each deployment makes a build: the ones seen least lately are only counted."""
    ana = UserFactory()
    await _add(
        session_maker,
        ana,
        *(_seen(ana, days=day, build=str(1764000000000 + day)) for day in range(12)),
    )

    response = await client.get("/admin/")

    assert response.text.count("Nov 24, 2025, 17:00") == 10
    assert "And 2 other builds." in response.text


async def test_the_lists_search_with_accents_and_case_aside(session_maker):
    """“elodie” finds Élodie in the list of accounts."""
    await _add(
        session_maker,
        UserFactory(name="Élodie", email="elodie@example.com"),
        UserFactory(name="Bob", email="bob@example.com"),
    )
    query = UserAdmin().search_query(select(User), "ÉLODIE")

    async with session_maker() as session:
        users = (await session.execute(query)).scalars().all()

    assert [user.name for user in users] == ["Élodie"]


async def test_the_lists_search_through_relationships(session_maker):
    """A search on a related column joins it, as sqladmin does."""
    ana = UserFactory(name="Ana")
    fanfare = FanfareFactory()
    await _add(
        session_maker,
        ana,
        fanfare,
        MusicianFactory(user_id=ana.id, fanfare_id=fanfare.id),
    )
    view = MusicianAdmin()
    view._search_fields = ["user.name"]
    query = view.search_query(select(Musician), "ana")

    async with session_maker() as session:
        musicians = (await session.execute(query)).scalars().all()

    assert [musician.user_id for musician in musicians] == [ana.id]


async def test_the_lists_find_a_row_by_its_id(session_maker):
    """A whole id, pasted with spaces around, finds its row; its name still
    finds it too."""
    fanfare = FanfareFactory()
    gig = EventFactory(fanfare_id=fanfare.id, name="Gig")
    other = EventFactory(fanfare_id=fanfare.id, name="Rehearsal")
    await _add(session_maker, fanfare, gig, other)

    async with session_maker() as session:
        by_id = await session.execute(
            EventAdmin().search_query(select(Event), f" {gig.id} ")
        )
        by_name = await session.execute(EventAdmin().search_query(select(Event), "gig"))
        assert [event.id for event in by_id.scalars()] == [gig.id]
        assert [event.id for event in by_name.scalars()] == [gig.id]


async def test_a_list_with_no_searchable_column_searches_by_id(session_maker):
    """The musicians have no searchable column: they get a search by id, and
    a term that is no id finds nothing. A list whose rows have no id keeps no
    search."""
    ana = UserFactory()
    fanfare = FanfareFactory()
    musician = MusicianFactory(user_id=ana.id, fanfare_id=fanfare.id)
    await _add(session_maker, ana, fanfare, musician)

    async with session_maker() as session:
        by_id = await session.execute(
            MusicianAdmin().search_query(select(Musician), str(musician.id))
        )
        by_text = await session.execute(
            MusicianAdmin().search_query(select(Musician), "ana")
        )
        assert [row.id for row in by_id.scalars()] == [musician.id]
        assert list(by_text.scalars()) == []

    assert MusicianAdmin().search_placeholder() == "ID"
    assert ClientVersionAdmin.column_searchable_list == []


async def test_the_home_shows_what_the_bands_store(client, session_maker, monkeypatch):
    """The fullest bands, with their files, their size and their share of the
    quota, flagged once nearly full; then the total."""
    monkeypatch.setattr(settings, "band_storage_quota", 10 * 1024**2)
    full = FanfareFactory(name="Brass Hoarders")
    light = FanfareFactory(name="Light Brass")
    full_piece = PieceFactory(fanfare_id=full.id)
    light_piece = PieceFactory(fanfare_id=light.id)
    await _add(
        session_maker,
        full,
        light,
        full_piece,
        light_piece,
        PartFactory(piece_id=full_piece.id, size=9 * 1024**2),
        PartFactory(piece_id=light_piece.id, size=512),
    )

    response = await client.get("/admin/")

    text = response.text
    assert "Default quota: 10 MB per band" in text
    assert text.index("Brass Hoarders") < text.index("Light Brass")
    assert "9 MB" in text
    assert "90%" in text
    assert "0.5 kB" in text
    assert text.count("Nearly full") == 1
    assert "9 MB in all, across 2 bands." in text
    assert "of 10 MB" not in text


async def test_the_home_shows_a_band_against_its_own_quota(
    client, session_maker, monkeypatch
):
    """A band with a quota of its own has its share counted against it, and
    the quota shown beside the share."""
    monkeypatch.setattr(settings, "band_storage_quota", 10 * 1024**2)
    band = FanfareFactory(name="Small Brass", storage_quota=1024)
    piece = PieceFactory(fanfare_id=band.id)
    await _add(session_maker, band, piece, PartFactory(piece_id=piece.id, size=900))

    text = (await client.get("/admin/")).text

    assert "88%" in text
    assert "of 1 kB" in text
    assert text.count("Nearly full") == 1


@pytest.mark.parametrize(
    ("own", "shown"),
    [(None, "10 MB, as every band"), (2 * 1024**3, "2 GB")],
    ids=["the default", "its own"],
)
async def test_a_band_page_shows_its_quota(monkeypatch, own, shown):
    """The band's page gives its quota, and says when it is the default."""
    monkeypatch.setattr(settings, "band_storage_quota", 10 * 1024**2)

    _, formatted = await FanfareAdmin().get_detail_value(
        FanfareFactory(storage_quota=own), "storage_quota"
    )

    assert formatted == shown


async def test_a_band_page_shows_what_the_band_stores(session_maker, monkeypatch):
    """The band's page gives its files and their size against its quota."""
    monkeypatch.setattr(settings, "band_storage_quota", 10 * 1024**2)
    band = FanfareFactory()
    piece = PieceFactory(fanfare_id=band.id)
    await _add(session_maker, band, piece, PartFactory(piece_id=piece.id, size=1024**2))
    request = Request({"type": "http", "path_params": {"pk": str(band.id)}})

    context = await FanfareAdmin().details_context(request)

    storage = context["storage"]
    assert (storage.files, storage.used, storage.quota) == (1, 1024**2, 10 * 1024**2)
    assert context["percent"](storage.share) == "10%"
