"""Suspending an account, removing an account's photo or a band's logo, and
telling of a content removed, from the backoffice, with the notice each
sends."""

from datetime import UTC, date, datetime, timedelta

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient
from sqlmodel import select

from fanfaron.database import get_session
from fanfaron.main import app
from fanfaron.models import (
    Fanfare,
    MusicianRole,
    PushSubscription,
    Rhythm,
    Subscription,
    SubscriptionStatus,
    User,
)
from fanfaron.routers.dependencies import get_redis
from fanfaron.services import moderation
from fanfaron.services.session import SESSION_COOKIE, create_session
from tests.factories import (
    FanfareFactory,
    MusicianFactory,
    OTPCodeFactory,
    PushSubscriptionFactory,
    UserFactory,
)
from tests.test_admin_forms import VIEWS

MODERATION = "/admin/moderation"
REASONS = {
    "reason": "Insults in the comments",
    "ground": "terms",
    "origin": "own_check",
}


@pytest.fixture
def fake_redis():
    """A Redis of its own for each test."""
    return fakeredis.aioredis.FakeRedis()


@pytest.fixture
async def backoffice(monkeypatch, db_session_maker, fake_redis):
    """The backoffice on the test's database and Redis, posting from itself."""

    async def fake_get_redis(_request):
        """The test Redis."""
        return fake_redis

    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    monkeypatch.setattr("fanfaron.admin.get_redis", fake_get_redis)
    for view in VIEWS:
        monkeypatch.setattr(view, "session_maker", db_session_maker)

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Origin": "http://test", "Sec-Fetch-Site": "same-origin"},
    ) as client:
        yield client


@pytest.fixture
def sent(monkeypatch):
    """The notices sent, by address. Sending to fails@example.com fails."""
    notices = []

    async def fake_send_mail(to, mail):
        """Keep the mail."""
        notices.append((to, mail.text))
        return to != "fails@example.com"

    async def fake_send_sms(to, message, _redis):
        """Keep the message."""
        notices.append((to, message))
        return True

    monkeypatch.setattr(
        "fanfaron.services.moderation_notices.send_mail", fake_send_mail
    )
    monkeypatch.setattr("fanfaron.services.moderation_notices.send_sms", fake_send_sms)
    return notices


@pytest.fixture
async def api(async_session, fake_redis):
    """A client of the app, on the test database and Redis."""

    async def override_session():
        """The test database session."""
        yield async_session

    async def override_redis():
        """The test Redis."""
        return fake_redis

    app.dependency_overrides[get_session] = override_session
    app.dependency_overrides[get_redis] = override_redis
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as client:
        yield client

    app.dependency_overrides.clear()


async def _add(session_maker, *rows):
    """Store the rows, in order."""
    async with session_maker() as session:
        for row in rows:
            session.add(row)
            await session.flush()

        await session.commit()


async def _user(session_maker, user):
    """The account as stored now."""
    async with session_maker() as session:
        return await session.get_one(User, user.id)


async def _send(backoffice, params, fields):
    """Open the moderation form, then send it filled with the fields."""
    page = await backoffice.get(MODERATION, params=params)
    token = page.text.split('name="token" value="')[1].split('"')[0]
    return await backoffice.post(
        MODERATION, params=params, data={"token": token, **fields}
    )


def _suspension(user):
    """The address of the account's suspension form."""
    return {"measure": "suspension", "user": str(user.id)}


async def test_suspending_signs_the_account_out_everywhere(
    backoffice, db_session_maker, fake_redis, sent
):
    """A suspension keeps its reason, ends every session of the account and
    drops its devices. Other accounts keep theirs."""
    user = UserFactory()
    other = UserFactory()
    await _add(
        db_session_maker,
        user,
        other,
        PushSubscriptionFactory(user_id=user.id),
        PushSubscriptionFactory(user_id=other.id),
    )
    await create_session(fake_redis, user.id)
    await create_session(fake_redis, user.id)
    kept = await create_session(fake_redis, other.id)

    response = await _send(backoffice, _suspension(user), REASONS)

    assert response.status_code == 200
    stored = await _user(db_session_maker, user)
    assert stored.suspended_at is not None
    assert stored.suspension_reason == "Insults in the comments"
    assert [key async for key in fake_redis.scan_iter("session:*")] == [
        f"session:{kept}".encode()
    ]
    async with db_session_maker() as session:
        devices = (await session.execute(select(PushSubscription))).scalars().all()

    assert [device.user_id for device in devices] == [other.id]


async def test_the_suspended_person_gets_the_reasons(
    backoffice, db_session_maker, sent
):
    """The person gets the notice with the reason, and the page says it left."""
    user = UserFactory(email="camille@example.com")
    await _add(db_session_maker, user)

    response = await _send(backoffice, _suspension(user), REASONS)

    assert [to for to, _ in sent] == ["camille@example.com"]
    assert "Insults in the comments" in sent[0][1]
    assert "The account is suspended." in response.text
    assert "The notice reached 1 of 1." in response.text


async def test_a_notice_that_did_not_leave_is_given_to_send_by_hand(
    backoffice, db_session_maker, sent
):
    """When the mail fails, the measure stays and the page gives the text to
    send by hand."""
    user = UserFactory(name="Camille", email="fails@example.com")
    await _add(db_session_maker, user)

    response = await _send(backoffice, _suspension(user), REASONS)

    assert (await _user(db_session_maker, user)).suspended_at is not None
    assert "The notice reached 0 of 1." in response.text
    assert "Write to Camille yourself" in response.text
    assert "Insults in the comments" in response.text


@pytest.mark.parametrize(
    ("fields", "error"),
    [
        ({**REASONS, "reason": "  "}, "Write the reason."),
        ({**REASONS, "ground": ""}, "Choose the ground."),
        ({**REASONS, "ground": "law", "law": " "}, "Write which law."),
        ({**REASONS, "origin": "rumour"}, "Choose the origin."),
    ],
)
async def test_a_notice_needs_its_reasons(
    backoffice, db_session_maker, sent, fields, error
):
    """Without a reason, a ground, the law with the law as ground, or an
    origin, the form comes back with an error: nothing is done or sent."""
    user = UserFactory()
    await _add(db_session_maker, user)

    response = await _send(backoffice, _suspension(user), fields)

    assert response.status_code == 200
    assert error in response.text
    assert (await _user(db_session_maker, user)).suspended_at is None
    assert sent == []


async def test_a_form_is_acted_on_once(backoffice, db_session_maker, sent):
    """The same form sent twice sends the notice once."""
    user = UserFactory()
    await _add(db_session_maker, user)
    page = await backoffice.get(MODERATION, params=_suspension(user))
    token = page.text.split('name="token" value="')[1].split('"')[0]
    data = {"token": token, **REASONS}

    await backoffice.post(MODERATION, params=_suspension(user), data=data)
    await _clear_suspension(db_session_maker, user)
    response = await backoffice.post(MODERATION, params=_suspension(user), data=data)

    assert "This form was already sent." in response.text
    assert len(sent) == 1


async def _clear_suspension(session_maker, user):
    """Lift the account's suspension, so its form shows again."""
    async with session_maker() as session:
        stored = await session.get_one(User, user.id)
        stored.suspended_at = None
        await session.commit()


async def test_the_form_warns_of_bands_left_without_board_or_payer(
    backoffice, db_session_maker
):
    """The form names the bands where the account is the only board member,
    and the bands whose subscription it pays."""
    user = UserFactory()
    alone = FanfareFactory(name="Alone Band")
    shared = FanfareFactory(name="Shared Band")
    colleague = UserFactory()
    await _add(
        db_session_maker,
        user,
        colleague,
        alone,
        shared,
        MusicianFactory(user_id=user.id, fanfare_id=alone.id, role=MusicianRole.BOARD),
        MusicianFactory(user_id=user.id, fanfare_id=shared.id, role=MusicianRole.BOARD),
        MusicianFactory(
            user_id=colleague.id, fanfare_id=shared.id, role=MusicianRole.BOARD
        ),
        Subscription(
            fanfare_id=shared.id,
            band_name="Shared Band",
            rhythm=Rhythm.MONTHLY,
            amount_cents=500,
            anchor_day=1,
            next_due_on=date(2027, 2, 1),
            status=SubscriptionStatus.ACTIVE,
            payer_user_id=user.id,
        ),
    )

    response = await backoffice.get(MODERATION, params=_suspension(user))

    assert "Only board member of: Alone Band." in response.text
    assert "Pays the subscription of: Shared Band." in response.text


async def test_the_form_says_who_gets_the_notice(backoffice, db_session_maker):
    """Before sending, the form says to whom the notice goes, how, and in which
    language."""
    by_mail = UserFactory(name="Camille", email="camille@example.com", locale="de")
    by_phone = UserFactory(name="Nina", email=None, phone="+33612345678")
    nobody = UserFactory(name="Léo", email=None, phone=None)
    await _add(db_session_maker, by_mail, by_phone, nobody)

    pages = [
        await backoffice.get(MODERATION, params=_suspension(user))
        for user in (by_mail, by_phone, nobody)
    ]

    assert "Camille, by e-mail to camille@example.com, in allemand" in pages[0].text
    assert "Nina, by SMS to +33612345678, in français" in pages[1].text
    assert "Léo, who has no e-mail and no phone" in pages[2].text


@pytest.mark.parametrize(
    ("changes", "measure", "done"),
    [
        (
            {"suspended_at": datetime(2027, 1, 4, 9, tzinfo=UTC)},
            "suspension",
            "This account is suspended since",
        ),
        ({"avatar": None}, "avatar", "This account has no photo."),
    ],
)
async def test_nothing_left_to_do_shows_no_form(
    backoffice, db_session_maker, changes, measure, done
):
    """An account already suspended, or without a photo, gets no form."""
    user = UserFactory(**changes)
    await _add(db_session_maker, user)

    response = await backoffice.get(
        MODERATION, params={"measure": measure, "user": str(user.id)}
    )

    assert done in response.text
    assert 'name="reason"' not in response.text


@pytest.mark.parametrize(
    "params",
    [
        {"measure": "suspension", "user": "not-an-id"},
        {"measure": "suspension", "user": "0190c2b4-6a7e-7000-8000-000000000000"},
        {"measure": "logo", "fanfare": "not-an-id"},
        {"measure": "logo"},
        {"measure": "ban"},
    ],
)
async def test_the_form_needs_something_to_act_on(backoffice, params):
    """A moderation page of an unknown measure, account or band is not found."""
    response = await backoffice.get(MODERATION, params=params)

    assert response.status_code == 404


@pytest.mark.parametrize(
    ("action", "measure", "key"),
    [
        ("user/action/suspend", "suspension", "user"),
        ("user/action/remove-avatar", "avatar", "user"),
        ("user/action/moderation-notice", "content", "user"),
        ("fanfare/action/remove-logo", "logo", "fanfare"),
        ("fanfare/action/moderation-notice", "content", "fanfare"),
    ],
)
async def test_the_actions_open_the_form(backoffice, action, measure, key):
    """Each moderation button of an account or a band leads to its form."""
    pk = "0190c2b4-6a7e-7000-8000-000000000000"

    response = await backoffice.get(f"/admin/{action}", params={"pks": pk})

    assert response.status_code == 303
    assert response.headers["location"].endswith(
        f"{MODERATION}?measure={measure}&{key}={pk}"
    )


async def test_lifting_the_suspension_lets_the_account_back(
    backoffice, db_session_maker, sent
):
    """Lifting the suspension clears it and its reason, and sends nothing."""
    user = UserFactory(
        suspended_at=datetime(2027, 1, 4, 9, tzinfo=UTC), suspension_reason="Spam"
    )
    await _add(db_session_maker, user)

    response = await backoffice.post(
        "/admin/user/action/lift-suspension", params={"pks": str(user.id)}
    )

    assert response.status_code == 303
    stored = await _user(db_session_maker, user)
    assert stored.suspended_at is None
    assert stored.suspension_reason is None
    assert sent == []


async def test_removing_the_photo_deletes_its_file(
    backoffice, db_session_maker, storage_dirs, sent
):
    """The operator removes an account's photo: the account shows none, the
    file is gone, and the person gets the notice."""
    user = UserFactory(avatar="avatar.png", email="camille@example.com")
    await _add(db_session_maker, user)
    (storage_dirs.public / "avatar.png").write_bytes(b"x")

    response = await _send(
        backoffice, {"measure": "avatar", "user": str(user.id)}, REASONS
    )

    assert "The photo is removed." in response.text
    assert (await _user(db_session_maker, user)).avatar is None
    assert not (storage_dirs.public / "avatar.png").exists()
    assert [to for to, _ in sent] == ["camille@example.com"]


async def _broken_clean_up(*_args):
    """Fail as a storage or a Redis that cannot be reached."""
    raise ConnectionError("unreachable")


@pytest.mark.parametrize(
    ("measure", "broken", "warning"),
    [
        ("suspension", "delete_user_sessions", "The sessions of the account"),
        ("avatar", "public_files", "The file could not be deleted"),
    ],
)
async def test_a_failed_clean_up_still_sends_the_notice(
    backoffice, db_session_maker, monkeypatch, sent, measure, broken, warning
):
    """When deleting the sessions or the file fails after the measure, the
    person still gets the notice, and the operator sees what was left."""
    if broken == "public_files":
        monkeypatch.setattr(moderation.public_files, "delete", _broken_clean_up)
    else:
        monkeypatch.setattr(moderation, broken, _broken_clean_up)

    user = UserFactory(avatar="avatar.png", email="camille@example.com")
    await _add(db_session_maker, user)

    response = await _send(
        backoffice, {"measure": measure, "user": str(user.id)}, REASONS
    )

    assert warning in response.text
    assert [to for to, _ in sent] == ["camille@example.com"]


async def test_a_logo_left_in_the_storage_still_tells_the_board(
    backoffice, db_session_maker, monkeypatch, sent
):
    """When deleting the logo files fails, the board still gets the notice."""
    monkeypatch.setattr(moderation, "delete_logo_files", _broken_clean_up)
    fanfare = await _band_with_board(db_session_maker, logo="logo.png")

    response = await _send(
        backoffice, {"measure": "logo", "fanfare": str(fanfare.id)}, REASONS
    )

    assert "The file could not be deleted" in response.text
    assert sorted(to for to, _ in sent) == ["+33612345678", "lea@example.com"]


async def _band_with_board(session_maker, **fanfare):
    """A band with two board members and a plain member."""
    band = FanfareFactory(name="Les Zigomards", **fanfare)
    lea = UserFactory(name="Léa", email="lea@example.com")
    nina = UserFactory(name="Nina", email=None, phone="+33612345678")
    member = UserFactory(email="member@example.com")
    await _add(
        session_maker,
        band,
        lea,
        nina,
        member,
        MusicianFactory(user_id=lea.id, fanfare_id=band.id, role=MusicianRole.BOARD),
        MusicianFactory(user_id=nina.id, fanfare_id=band.id, role=MusicianRole.BOARD),
        MusicianFactory(user_id=member.id, fanfare_id=band.id),
    )
    return band


async def test_removing_the_logo_tells_the_board(
    backoffice, db_session_maker, storage_dirs, sent
):
    """The operator removes a band's logo: the band shows none, the file is
    gone, and each board member gets the notice."""
    fanfare = await _band_with_board(db_session_maker, logo="logo.png")
    (storage_dirs.public / "logo.png").write_bytes(b"x")

    response = await _send(
        backoffice, {"measure": "logo", "fanfare": str(fanfare.id)}, REASONS
    )

    assert "The logo is removed." in response.text
    async with db_session_maker() as session:
        assert (await session.get_one(Fanfare, fanfare.id)).logo is None

    assert not (storage_dirs.public / "logo.png").exists()
    assert sorted(to for to, _ in sent) == ["+33612345678", "lea@example.com"]


async def test_a_band_without_logo_shows_no_form(backoffice, db_session_maker):
    """A band without a logo gets no form to remove it."""
    fanfare = FanfareFactory(logo=None)
    await _add(db_session_maker, fanfare)

    response = await backoffice.get(
        MODERATION, params={"measure": "logo", "fanfare": str(fanfare.id)}
    )

    assert "This band has no logo." in response.text
    assert 'name="reason"' not in response.text


async def test_the_board_learns_of_a_content_removed(
    backoffice, db_session_maker, sent
):
    """A notice about a band goes to its board, with the content described and
    the law named."""
    fanfare = await _band_with_board(db_session_maker)
    fields = {
        "content": "The file Waltz.pdf",
        "reason": "The publisher holds the rights",
        "ground": "law",
        "law": "copyright",
        "origin": "report",
        "notifier": "Example Editions",
    }

    response = await _send(
        backoffice, {"measure": "content", "fanfare": str(fanfare.id)}, fields
    )

    assert "The notice reached 2 of 2." in response.text
    mail = dict(sent)["lea@example.com"]
    assert "The file Waltz.pdf" in mail
    assert "copyright" in mail
    assert "Example Editions" in mail


async def test_the_author_learns_of_a_content_changed(
    backoffice, db_session_maker, sent
):
    """A notice about an account goes to that person, for a content changed.
    Who reported is left out of an own check."""
    user = UserFactory(email="camille@example.com", locale="en")
    await _add(db_session_maker, user)
    fields = {
        **REASONS,
        "content": "Your account name",
        "change": "changed",
        "notifier": "Someone",
    }

    await _send(backoffice, {"measure": "content", "user": str(user.id)}, fields)

    assert len(sent) == 1
    assert "the Fanfaron team changed this content:" in sent[0][1]
    assert "Someone" not in sent[0][1]


async def test_a_content_notice_needs_the_content(backoffice, db_session_maker, sent):
    """A notice about a content that is not described is refused."""
    user = UserFactory()
    await _add(db_session_maker, user)

    response = await _send(
        backoffice, {"measure": "content", "user": str(user.id)}, REASONS
    )

    assert "Describe the content." in response.text
    assert sent == []


async def test_a_band_without_board_gets_no_notice(backoffice, db_session_maker, sent):
    """A band with nobody on its board: the form and the result say nobody gets
    the notice."""
    fanfare = FanfareFactory()
    await _add(db_session_maker, fanfare)
    params = {"measure": "content", "fanfare": str(fanfare.id)}

    page = await backoffice.get(MODERATION, params=params)
    response = await _send(backoffice, params, {**REASONS, "content": "A note"})

    assert "The band has no board member: nobody will get the notice." in page.text
    assert "Nobody got the notice: the band has no board member." in response.text
    assert sent == []


async def test_a_suspended_account_cannot_sign_in(api, async_session, fake_redis):
    """The right code of a suspended account opens no session: the app is told
    the account is suspended."""
    user = UserFactory(email="suspended@example.com", suspended_at=datetime.now(UTC))
    async_session.add_all(
        [
            user,
            OTPCodeFactory(
                identifier="suspended@example.com",
                code="123456",
                expires_at=datetime.now(UTC) + timedelta(minutes=5),
            ),
        ]
    )
    await async_session.commit()

    response = await api.post(
        "/api/auth/login/verify",
        json={"identifier": "suspended@example.com", "code": "123456"},
    )

    assert response.status_code == 403
    assert response.json()["code"] == "account_suspended"
    assert [key async for key in fake_redis.scan_iter("session:*")] == []


async def test_a_session_of_a_suspended_account_is_refused(
    api, async_session, fake_redis
):
    """A session left to a suspended account opens nothing."""
    user = UserFactory(suspended_at=datetime.now(UTC))
    async_session.add(user)
    await async_session.commit()
    session_id = await create_session(fake_redis, user.id)

    api.cookies.set(SESSION_COOKIE, session_id)
    response = await api.get("/api/auth/me")

    assert response.status_code == 401


async def test_the_feeds_of_a_suspended_account_stop(api, async_session):
    """The personal feed and the band feeds of a suspended account answer as
    an unknown token does."""
    user = UserFactory(suspended_at=datetime.now(UTC))
    fanfare = FanfareFactory()
    musician = MusicianFactory(user_id=user.id, fanfare_id=fanfare.id)
    async_session.add_all([user, fanfare])
    await async_session.flush()
    async_session.add(musician)
    await async_session.commit()

    personal = await api.get(f"/api/calendar/user/{user.calendar_token}.ics")
    band = await api.get(f"/api/calendar/fanfare/{musician.calendar_token}.ics")

    assert personal.status_code == 404
    assert band.status_code == 404
