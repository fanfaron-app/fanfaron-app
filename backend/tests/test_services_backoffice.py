from datetime import UTC, date, datetime, timedelta

import pytest

from fanfaron.models import (
    Activity,
    ActivityType,
    BandCover,
    ClientVersion,
    CoverSource,
    InvitationOutcome,
    MusicianRole,
)
from fanfaron.services.backoffice import (
    adoption,
    band_covers,
    bandless_accounts,
    bands_being_deleted,
    is_quiet,
    new_bands_with_steps_left,
    search,
    seen_builds,
    waiting_board_invitations,
)
from fanfaron.services.cover import FREE_MONTHS, add_months
from tests.factories import (
    EventFactory,
    FanfareFactory,
    InvitationFactory,
    MusicianFactory,
    UserFactory,
)

NOW = datetime(2026, 12, 3, 12, tzinfo=UTC)


async def _add(session, *rows):
    """Store the rows in the order given: some foreign keys have no relationship
    for the session to order them by."""
    for row in rows:
        session.add(row)
        await session.flush()

    await session.commit()


def _seen(user, *, days, platform="pwa", build="1764000000000", native=None):
    """A build of the app the account ran some days ago."""
    return ClientVersion(
        user_id=user.id,
        platform=platform,
        build=build,
        native_build=native,
        created_at=NOW - timedelta(days=days),
        updated_at=NOW - timedelta(days=days),
    )


def _activity(fanfare, *, days, kind=ActivityType.EVENT_CREATED):
    """Something that showed in the band's feed some days ago."""
    return Activity(
        fanfare_id=fanfare.id,
        type=kind,
        payload={},
        created_at=NOW - timedelta(days=days),
    )


def _board_invitation(fanfare, *, days, contact="ana@example.com", **fields):
    """A board invitation sent some days ago, and the account it made."""
    user = UserFactory(name="", email=contact)
    invitation = InvitationFactory(
        **{
            "user_id": user.id,
            "fanfare_id": fanfare.id,
            "role": MusicianRole.BOARD,
            "identifier": contact,
            "created_at": NOW - timedelta(days=days),
            "updated_at": NOW,
        }
        | fields
    )
    return user, invitation


async def test_a_board_invitation_waiting_over_a_week_is_listed(async_session):
    """The contact, the band and whether its board is empty are given."""
    fanfare = FanfareFactory(name="Tilleuls")
    await _add(async_session, fanfare, *_board_invitation(fanfare, days=12))

    [invitation] = await waiting_board_invitations(async_session, NOW)

    assert invitation.fanfare.id == fanfare.id
    assert invitation.contact == "ana@example.com"
    assert invitation.invited_at == NOW - timedelta(days=12)
    assert not invitation.board_joined


async def test_a_board_invitation_to_a_band_with_a_board_says_so(async_session):
    """Someone on the board already: the band is not left without one."""
    fanfare = FanfareFactory()
    founder = UserFactory()
    await _add(
        async_session,
        fanfare,
        founder,
        MusicianFactory(
            user_id=founder.id,
            fanfare_id=fanfare.id,
            role=MusicianRole.BOARD,
        ),
        *_board_invitation(fanfare, days=8),
    )

    [invitation] = await waiting_board_invitations(async_session, NOW)

    assert invitation.board_joined


async def test_an_expired_board_invitation_stays_while_the_band_is_empty(
    async_session,
):
    """Nobody answered in time and nobody sits on the board: the band would be
    lost from view. Once the person is invited again, the old one goes."""
    expired = {
        "expires_at": NOW - timedelta(days=6),
        "resolved_at": NOW - timedelta(days=6),
        "outcome": InvitationOutcome.EXPIRED,
    }
    empty, again = FanfareFactory(), FanfareFactory()
    user, _invitation = _board_invitation(
        again, days=20, contact="bea@example.com", **expired
    )
    await _add(
        async_session,
        empty,
        again,
        *_board_invitation(empty, days=20, **expired),
        user,
        _invitation,
        InvitationFactory(
            user_id=user.id,
            fanfare_id=again.id,
            role=MusicianRole.BOARD,
            created_at=NOW - timedelta(days=1),
        ),
    )

    [invitation] = await waiting_board_invitations(async_session, NOW)

    assert invitation.fanfare.id == empty.id
    assert invitation.expired


async def test_a_board_invitation_a_band_sent_is_not_listed(async_session):
    """Only those the team sent: a band inviting a second board member in the
    app is its own business."""
    fanfare = FanfareFactory()
    inviter = UserFactory()
    await _add(
        async_session,
        fanfare,
        inviter,
        *_board_invitation(fanfare, days=12, invited_by_id=inviter.id),
    )

    assert await waiting_board_invitations(async_session, NOW) == []


async def test_an_expired_board_invitation_goes_once_its_contact_is_forgotten(
    async_session,
):
    """Past 30 days, its contact is cleared: the row would say nothing."""
    empty = FanfareFactory()
    await _add(
        async_session,
        empty,
        *_board_invitation(
            empty,
            days=60,
            expires_at=NOW - timedelta(days=31),
            resolved_at=NOW - timedelta(days=31),
            outcome=InvitationOutcome.EXPIRED,
        ),
    )

    assert await waiting_board_invitations(async_session, NOW) == []


@pytest.mark.parametrize(
    ("days", "fields"),
    [
        (3, {}),
        (12, {"resolved_at": NOW, "outcome": InvitationOutcome.ACCEPTED}),
        (12, {"role": MusicianRole.MEMBER}),
        (12, {"resolved_at": NOW, "outcome": InvitationOutcome.WITHDRAWN}),
    ],
    ids=["recent", "accepted", "member", "withdrawn"],
)
async def test_other_invitations_are_not_listed(async_session, days, fields):
    """A recent invitation, an accepted one, a member's or a cancelled one
    waits for nobody on the team."""
    fanfare = FanfareFactory()
    await _add(async_session, fanfare, *_board_invitation(fanfare, days=days, **fields))

    assert await waiting_board_invitations(async_session, NOW) == []


async def test_the_invitations_of_a_band_being_deleted_are_not_listed(async_session):
    """A band about to be deleted needs no board."""
    fanfare = FanfareFactory(deletion_requested_at=NOW)
    await _add(async_session, fanfare, *_board_invitation(fanfare, days=12))

    assert await waiting_board_invitations(async_session, NOW) == []


async def test_the_invitations_of_a_demo_band_are_not_listed(async_session):
    """A demo band is no one's real band."""
    owner = UserFactory()
    fanfare = FanfareFactory(demo_owner_id=owner.id)
    await _add(async_session, owner, fanfare, *_board_invitation(fanfare, days=12))

    assert await waiting_board_invitations(async_session, NOW) == []


async def test_a_new_band_with_steps_left_is_listed(async_session):
    """Its card, its last activity and whether its board joined are given."""
    fanfare = FanfareFactory(
        shows_getting_started=True, created_at=NOW - timedelta(days=18)
    )
    await _add(
        async_session,
        fanfare,
        EventFactory(fanfare_id=fanfare.id),
        _activity(fanfare, days=20),
        _activity(fanfare, days=15),
    )

    [band] = await new_bands_with_steps_left(async_session, NOW)

    assert band.fanfare.id == fanfare.id
    assert band.steps_done == 1
    assert band.steps_left == ["invite", "sheet_music", "announcement"]
    assert band.last_activity == NOW - timedelta(days=15)
    assert not band.board_joined
    assert is_quiet(band, NOW)


async def test_a_new_band_active_lately_is_not_quiet(async_session):
    """Something in its feed two days ago: the band is moving."""
    fanfare = FanfareFactory(
        shows_getting_started=True, created_at=NOW - timedelta(days=5)
    )
    await _add(async_session, fanfare, _activity(fanfare, days=2))

    [band] = await new_bands_with_steps_left(async_session, NOW)

    assert not is_quiet(band, NOW)


async def test_a_new_band_without_activity_is_not_quiet(async_session):
    """A band with an empty feed has no last activity to judge."""
    fanfare = FanfareFactory(
        shows_getting_started=True, created_at=NOW - timedelta(days=5)
    )
    await _add(async_session, fanfare)

    [band] = await new_bands_with_steps_left(async_session, NOW)

    assert band.last_activity is None
    assert not is_quiet(band, NOW)


@pytest.mark.parametrize(
    "fields",
    [
        {"shows_getting_started": False},
        {"created_at": NOW - timedelta(days=61)},
        {"deletion_requested_at": NOW},
    ],
    ids=["older-than-the-card", "past-60-days", "being-deleted"],
)
async def test_bands_without_a_card_are_not_listed(async_session, fields):
    """A band with no getting started card has no steps left to show."""
    fanfare = FanfareFactory(
        **{"shows_getting_started": True, "created_at": NOW - timedelta(days=5)}
        | fields
    )
    await _add(async_session, fanfare)

    assert await new_bands_with_steps_left(async_session, NOW) == []


async def test_a_band_that_took_every_step_is_not_listed(async_session):
    """With every section off and a musician invited, nothing is left to do."""
    fanfare = FanfareFactory(
        shows_getting_started=True,
        created_at=NOW - timedelta(days=5),
        events_enabled=False,
        partitions_enabled=False,
        announcements_enabled=False,
    )
    member = UserFactory()
    await _add(
        async_session,
        fanfare,
        member,
        MusicianFactory(user_id=member.id, fanfare_id=fanfare.id),
    )

    assert await new_bands_with_steps_left(async_session, NOW) == []


async def test_bands_that_took_every_step_leave_room_for_the_others(
    async_session, monkeypatch
):
    """The newest band took every step: the list still holds one with steps
    left, and no more than its length."""
    monkeypatch.setattr("fanfaron.services.backoffice.LIST_LIMIT", 1)
    done = FanfareFactory(
        shows_getting_started=True,
        created_at=NOW - timedelta(days=1),
        events_enabled=False,
        partitions_enabled=False,
        announcements_enabled=False,
    )
    waiting = FanfareFactory(
        shows_getting_started=True, created_at=NOW - timedelta(days=9)
    )
    older = FanfareFactory(
        shows_getting_started=True, created_at=NOW - timedelta(days=20)
    )
    member = UserFactory()
    await _add(
        async_session,
        done,
        waiting,
        older,
        member,
        MusicianFactory(user_id=member.id, fanfare_id=done.id),
    )

    bands = await new_bands_with_steps_left(async_session, NOW)

    assert [band.fanfare.id for band in bands] == [waiting.id]


async def test_an_account_that_used_the_app_without_a_band_is_listed(async_session):
    """Newest first, with whether it opened a demo band."""
    older = UserFactory(name="Elie", created_at=NOW - timedelta(days=6))
    newer = UserFactory(name="Dominique", created_at=NOW - timedelta(days=2))
    demo = FanfareFactory(demo_owner_id=newer.id)
    await _add(
        async_session,
        older,
        newer,
        demo,
        MusicianFactory(
            user_id=newer.id,
            fanfare_id=demo.id,
            role=MusicianRole.BOARD,
        ),
        _seen(older, days=6),
        _seen(newer, days=1),
    )

    accounts = await bandless_accounts(async_session)

    assert [(a.user.name, a.opened_demo) for a in accounts] == [
        ("Dominique", True),
        ("Elie", False),
    ]


async def test_accounts_in_a_band_or_that_never_came_are_not_listed(async_session):
    """An invited account is in a band; one that never opened the app is the
    trace of a declined invitation; a made-up musician is no one. An account
    whose invitation lapsed is in no band."""
    fanfare = FanfareFactory()
    lapsed = UserFactory(name="Lou")
    invited = UserFactory()
    never_came = UserFactory()
    made_up = UserFactory(demo_fanfare_id=fanfare.id)
    await _add(
        async_session,
        fanfare,
        invited,
        never_came,
        made_up,
        InvitationFactory(user_id=invited.id, fanfare_id=fanfare.id),
        lapsed,
        InvitationFactory(
            user_id=lapsed.id,
            fanfare_id=fanfare.id,
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        ),
        _seen(invited, days=1),
        _seen(made_up, days=1),
        _seen(lapsed, days=1),
    )

    accounts = await bandless_accounts(async_session)

    assert [a.user.name for a in accounts] == ["Lou"]


async def test_an_account_that_left_its_band_is_listed(async_session):
    """Having left every band, the account is in none."""
    fanfare = FanfareFactory()
    user = UserFactory()
    await _add(
        async_session,
        fanfare,
        user,
        MusicianFactory(user_id=user.id, fanfare_id=fanfare.id, left_at=NOW),
        _seen(user, days=1),
    )

    [account] = await bandless_accounts(async_session)

    assert account.user.id == user.id


async def test_bands_being_deleted_come_with_their_date(async_session):
    """Soonest first, each with the day it goes."""
    later = FanfareFactory(name="Later", deletion_requested_at=NOW - timedelta(days=2))
    sooner = FanfareFactory(
        name="Sooner", deletion_requested_at=NOW - timedelta(days=10)
    )
    await _add(async_session, later, sooner, FanfareFactory())

    bands = await bands_being_deleted(async_session)

    assert [(f.name, due) for f, due in bands] == [
        ("Sooner", NOW + timedelta(days=20)),
        ("Later", NOW + timedelta(days=28)),
    ]


async def test_no_cover_to_look_at_before_billing_is_launched(async_session):
    """Every band is covered until then."""
    await _add(async_session, FanfareFactory())

    assert await band_covers(async_session, NOW) is None


@pytest.fixture
def launched(monkeypatch):
    """Billing launched long ago."""
    monkeypatch.setattr(
        "fanfaron.config.settings.billing_launch_date", date(2020, 1, 1)
    )


async def test_the_covers_ending_soon_and_the_read_only_bands_are_listed(
    async_session, launched
):
    """Free months or offered time ending within 30 days, and bands without
    cover, each soonest first; the others only count."""
    free_ending = FanfareFactory(name="Free", created_at=NOW - timedelta(days=170))
    free = FanfareFactory(name="Young", created_at=NOW - timedelta(days=30))
    offered = FanfareFactory(name="Offered", created_at=NOW - timedelta(days=400))
    lapsed = FanfareFactory(name="Lapsed", created_at=NOW - timedelta(days=400))
    old = FanfareFactory(name="Old", created_at=NOW - timedelta(days=500))
    await _add(
        async_session,
        free_ending,
        free,
        offered,
        lapsed,
        old,
        BandCover(
            fanfare_id=offered.id,
            source=CoverSource.GIFT,
            starts_at=NOW - timedelta(days=60),
            ends_at=NOW + timedelta(days=5),
        ),
        BandCover(
            fanfare_id=lapsed.id,
            source=CoverSource.GIFT,
            starts_at=NOW - timedelta(days=60),
            ends_at=NOW + timedelta(days=60),
            revoked_at=NOW - timedelta(days=3),
        ),
        FanfareFactory(name="Going", deletion_requested_at=NOW),
    )

    covers = await band_covers(async_session, NOW)

    assert covers is not None
    assert [row.fanfare.name for row in covers.ending] == ["Offered", "Free"]
    assert [(row.fanfare.name, row.read_only_since) for row in covers.read_only] == [
        ("Old", add_months(old.created_at, FREE_MONTHS)),
        ("Lapsed", NOW - timedelta(days=3)),
    ]
    assert (covers.counts.free, covers.counts.covered, covers.counts.read_only) == (
        2,
        1,
        2,
    )


async def test_adoption_counts_the_real_accounts_and_bands(async_session):
    """Demo bands, bands being deleted, accounts nobody used, made-up musicians
    and the events marked as held by the app are left out."""
    band = FanfareFactory()
    quiet = FanfareFactory()
    going = FanfareFactory(deletion_requested_at=NOW)
    regular = UserFactory(created_at=NOW - timedelta(days=200))
    newcomer = UserFactory(created_at=NOW - timedelta(days=3))
    lonely = UserFactory(created_at=NOW - timedelta(days=10))
    demo = FanfareFactory(
        demo_owner_id=lonely.id, demo_opened_at=NOW - timedelta(days=1)
    )
    other_demo = FanfareFactory(
        demo_owner_id=newcomer.id, demo_opened_at=NOW - timedelta(days=2)
    )
    stale_demo = FanfareFactory(
        demo_owner_id=regular.id, demo_opened_at=NOW - timedelta(days=40)
    )
    made_up = UserFactory(demo_fanfare_id=demo.id, created_at=NOW - timedelta(days=1))
    never_used = UserFactory(created_at=NOW - timedelta(days=4))
    await _add(
        async_session,
        band,
        quiet,
        going,
        regular,
        newcomer,
        lonely,
        demo,
        other_demo,
        stale_demo,
        made_up,
        never_used,
        MusicianFactory(user_id=regular.id, fanfare_id=band.id),
        MusicianFactory(user_id=newcomer.id, fanfare_id=band.id),
        MusicianFactory(user_id=lonely.id, fanfare_id=demo.id),
        _seen(regular, days=2),
        _seen(regular, days=20, platform="android"),
        _seen(newcomer, days=12),
        _seen(lonely, days=45),
        _seen(made_up, days=1),
        _activity(band, days=1),
        _activity(quiet, days=2, kind=ActivityType.EVENT_HELD),
        _activity(demo, days=1),
        _activity(going, days=1),
    )

    numbers = await adoption(async_session, NOW)

    assert numbers.accounts == 3
    assert (numbers.active_7d, numbers.active_30d) == (1, 2)
    assert (numbers.bands, numbers.active_bands_7d) == (2, 1)
    assert (numbers.new_accounts_30d, numbers.new_without_band_30d) == (2, 1)
    assert (numbers.demos_opened_30d, numbers.demos_opened_by_bandless_30d) == (2, 1)


async def test_the_builds_seen_lately_are_grouped(async_session):
    """One row per build, with how many accounts ran it, latest seen first;
    a build last seen over 30 days ago is left out."""
    ana = UserFactory()
    bob = UserFactory()
    await _add(
        async_session,
        ana,
        bob,
        _seen(ana, days=1),
        _seen(bob, days=3),
        _seen(bob, days=5, platform="android", build="1763000000000", native="14"),
        _seen(ana, days=40, build="1760000000000"),
    )

    builds = await seen_builds(async_session, NOW)

    assert [
        (b.platform, b.build, b.native_build, b.accounts, b.last_seen) for b in builds
    ] == [
        ("pwa", "1764000000000", None, 2, NOW - timedelta(days=1)),
        ("android", "1763000000000", "14", 1, NOW - timedelta(days=5)),
    ]


async def test_search_finds_accounts_and_bands(async_session):
    """By name or part of an e-mail address, a phone number however written,
    and a band by name or slug; demo bands and made-up musicians are left out."""
    ana = UserFactory(name="Ana Lopez", email="ana@example.com")
    bob = UserFactory(name="Bob", email=None, phone="+33612345678")
    demo = FanfareFactory(name="Brass demo", demo_owner_id=ana.id)
    made_up = UserFactory(name="Ana Demo", demo_fanfare_id=demo.id)
    band = FanfareFactory(name="Brass Pirates", slug="brass-pirates")
    await _add(async_session, ana, bob, demo, made_up, band)

    by_name = await search(async_session, "  ana ")
    by_mail = await search(async_session, "example.com")
    by_phone = await search(async_session, "06 12 34 56 78")
    by_band = await search(async_session, "pirates")

    assert [u.name for u in by_name.users] == ["Ana Lopez"]
    assert [u.name for u in by_mail.users] == ["Ana Lopez"]
    assert [u.name for u in by_phone.users] == ["Bob"]
    assert [f.name for f in by_band.fanfares] == ["Brass Pirates"]
    assert (await search(async_session, "brass")).fanfares == [band]


async def test_search_sets_accents_and_case_aside(async_session):
    """“elodie” finds Élodie, and “EPINAL” the band of Épinal."""
    await _add(
        async_session,
        UserFactory(name="Élodie", email="elodie@example.com"),
        FanfareFactory(name="Fanfare d’Épinal", slug="fanfare-d-epinal"),
    )

    results = await search(async_session, "élodie")
    band = await search(async_session, "ÉPINAL")

    assert [u.name for u in results.users] == ["Élodie"]
    assert [u.name for u in (await search(async_session, "ELODIE")).users] == ["Élodie"]
    assert [f.name for f in band.fanfares] == ["Fanfare d’Épinal"]


async def test_search_takes_wildcards_as_text(async_session):
    """A percent sign matches only itself."""
    await _add(async_session, UserFactory(name="Ana"))

    results = await search(async_session, "%")

    assert results.users == []
    assert results.fanfares == []
