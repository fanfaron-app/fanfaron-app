"""The notice sent to the people a moderation measure concerns."""

from datetime import UTC, date, datetime

import fakeredis.aioredis
import pytest

from fanfaron.models import MusicianRole
from fanfaron.services import moderation_notices
from fanfaron.services.moderation_notices import (
    Channel,
    Decision,
    Ground,
    Measure,
    Origin,
    board_members,
    moderation_mail,
    moderation_sms,
    send_notice,
    terms_url,
)
from tests.factories import FanfareFactory, MusicianFactory, UserFactory

DAY = date(2027, 1, 4)


def _decision(**changes):
    """A suspension for insults, found by our own check, with the changes."""
    values = {
        "measure": Measure.SUSPENSION,
        "day": DAY,
        "reason": "Insults in the comments",
        "ground": Ground.TERMS,
        "origin": Origin.OWN_CHECK,
    }
    return Decision(**{**values, **changes})


@pytest.fixture
def fake_redis():
    """A Redis of its own for each test."""
    return fakeredis.aioredis.FakeRedis()


def test_the_mail_tells_what_why_and_how_to_contest():
    """A suspension notice gives the measure, its duration, its origin, the
    reason, the terms, and the ways to contest. Answers go to the team."""
    mail = moderation_mail(_decision(), "en")

    assert mail.subject == "Your Fanfaron account is suspended"
    assert mail.reply_to == "contact@fanfaron.app"
    assert "On January 4, 2027, the Fanfaron team suspended your account." in mail.text
    assert "Duration: Until further notice" in mail.text
    assert "Origin: Our own check" in mail.text
    assert "Decided by: A person, with no automated tool" in mail.text
    assert "Why: Insults in the comments" in mail.text
    assert "This breaks the terms of use." in mail.text
    assert terms_url() in mail.text
    assert "Arcom" in mail.text
    assert mail.html is not None
    assert "Insults in the comments" in mail.html
    assert "you sit on the board" not in mail.html


def test_the_mail_names_the_law_and_who_reported():
    """With the law as ground, the notice names the law; after a report with a
    notifier, it names who reported."""
    decision = _decision(
        measure=Measure.AVATAR,
        ground=Ground.LAW,
        law="copyright",
        origin=Origin.REPORT,
        notifier="Example Editions",
    )

    mail = moderation_mail(decision, "en")

    assert "This is against the law: copyright." in mail.text
    assert "Origin: A report from Example Editions" in mail.text
    assert "Duration: Final" in mail.text


def test_a_report_without_notifier_names_nobody():
    """After a report with no notifier, the notice only says it was a report."""
    mail = moderation_mail(_decision(origin=Origin.REPORT), "en")

    assert "Origin: A report\n" in mail.text


def test_the_board_learns_which_content_and_why_it_gets_the_notice():
    """A content removed from a band, sent to its board, names the band and the
    content, and says why the board gets it."""
    decision = _decision(
        measure=Measure.CONTENT_REMOVED,
        band="Les Zigomards",
        content="The file “Waltz.pdf”",
        to_board=True,
    )

    mail = moderation_mail(decision, "en")

    assert "removed this content from Les Zigomards:" in mail.text
    assert "The file “Waltz.pdf”" in mail.text
    assert "we do not know who added it" in mail.text
    assert mail.html is not None
    assert "you sit on the board of Les Zigomards" in mail.html


def test_a_content_outside_a_band_names_no_band():
    """A content changed on an account, sent to its author, names no band."""
    decision = _decision(measure=Measure.CONTENT_CHANGED, content="The account name")

    mail = moderation_mail(decision, "en")

    assert "the Fanfaron team changed this content:" in mail.text
    assert "we do not know who added it" not in mail.text


def test_a_logo_notice_goes_to_the_board_without_the_unknown_author_line():
    """A logo notice names the band, and does not say the author is unknown."""
    decision = _decision(measure=Measure.LOGO, band="Les Zigomards", to_board=True)

    mail = moderation_mail(decision, "en")

    assert mail.subject == "We removed the logo of Les Zigomards"
    assert "we do not know who added it" not in mail.text


def test_the_mail_escapes_the_reason():
    """The reason is text: markup in it shows as written."""
    mail = moderation_mail(_decision(reason="<b>Spam</b>"), "en")

    assert mail.html is not None
    assert "&lt;b&gt;Spam&lt;/b&gt;" in mail.html


def test_the_mail_is_in_the_reader_language():
    """The notice reads in the reader's language; the reason stays as written."""
    mail = moderation_mail(_decision(), "fr")

    assert mail.subject == "Votre compte Fanfaron est suspendu"
    assert "Insults in the comments" in mail.text


@pytest.mark.parametrize(
    ("changes", "ground"),
    [
        ({}, "(against the terms of use)"),
        ({"ground": Ground.LAW, "law": "copyright"}, "(against the law: copyright)"),
    ],
)
def test_the_sms_gives_the_reason_the_ground_and_where_to_write(changes, ground):
    """The text message gives the reason, the ground, the team's address and
    the terms' section on rights."""
    message = moderation_sms(_decision(**changes), "en")

    assert "your account is suspended since January 4, 2027" in message
    assert f"Why: Insults in the comments {ground}" in message
    assert "write to contact@fanfaron.app" in message
    assert message.endswith(terms_url())


def test_the_content_sms_names_the_content():
    """The text message of a content removed names the content."""
    decision = _decision(measure=Measure.CONTENT_REMOVED, content="The file Waltz.pdf")

    message = moderation_sms(decision, "en")

    assert "we removed this content on January 4, 2027: The file Waltz.pdf." in message


async def test_each_person_gets_the_notice_by_the_way_they_can(monkeypatch, fake_redis):
    """An account with an e-mail gets a mail, one with a phone only an SMS, one
    with neither nothing; each in their language. A failed send is told."""
    mails, messages = [], []

    async def fake_send_mail(to, mail):
        """Keep the mail; fail for the second address."""
        mails.append((to, mail))
        return to != "fails@example.com"

    async def fake_send_sms(to, message, _redis):
        """Keep the message."""
        messages.append((to, message))
        return True

    monkeypatch.setattr(moderation_notices, "send_mail", fake_send_mail)
    monkeypatch.setattr(moderation_notices, "send_sms", fake_send_sms)
    by_mail = UserFactory(name="Mail", email="mail@example.com", locale="en")
    failing = UserFactory(name="Fails", email="fails@example.com", locale="de")
    by_phone = UserFactory(name="Phone", email=None, phone="+33612345678")
    unreachable = UserFactory(name="Nobody", email=None, phone=None)

    deliveries = await send_notice(
        _decision(), [by_mail, failing, by_phone, unreachable], fake_redis
    )

    assert [(d.name, d.channel, d.locale, d.sent) for d in deliveries] == [
        ("Mail", Channel.EMAIL, "en", True),
        ("Fails", Channel.EMAIL, "de", False),
        ("Phone", Channel.SMS, "fr", True),
        ("Nobody", Channel.NONE, "fr", False),
    ]
    assert [to for to, _ in mails] == ["mail@example.com", "fails@example.com"]
    assert messages == [("+33612345678", deliveries[2].text)]
    assert "Insults in the comments" in deliveries[1].text
    assert "Insults in the comments" in deliveries[3].text


async def test_the_board_is_its_current_members(async_session):
    """The board members of a band, by name: not its other members, not those
    who left, not another band's board."""
    fanfare = FanfareFactory()
    other = FanfareFactory()
    zoe, adam, member, gone, elsewhere = (
        UserFactory(name=name) for name in ("Zoé", "Adam", "Member", "Gone", "Other")
    )
    async_session.add_all([fanfare, other, zoe, adam, member, gone, elsewhere])
    await async_session.flush()
    async_session.add_all(
        [
            MusicianFactory(
                user_id=zoe.id, fanfare_id=fanfare.id, role=MusicianRole.BOARD
            ),
            MusicianFactory(
                user_id=adam.id, fanfare_id=fanfare.id, role=MusicianRole.BOARD
            ),
            MusicianFactory(user_id=member.id, fanfare_id=fanfare.id),
            MusicianFactory(
                user_id=gone.id,
                fanfare_id=fanfare.id,
                role=MusicianRole.BOARD,
                left_at=datetime(2026, 1, 1, tzinfo=UTC),
            ),
            MusicianFactory(
                user_id=elsewhere.id, fanfare_id=other.id, role=MusicianRole.BOARD
            ),
        ]
    )
    await async_session.commit()

    board = await board_members(async_session, fanfare.id)

    assert [user.name for user in board] == ["Adam", "Zoé"]


async def test_an_error_while_sending_counts_as_a_failure(monkeypatch, fake_redis):
    """A send that raises is told as not sent, with the text to send by hand,
    and the next person still gets the notice."""

    async def broken_send_mail(_to, _mail):
        """Fail as a mail server that cannot be reached."""
        raise ValueError("Header values may not contain linefeed")

    async def broken_send_sms(_to, _message, _redis):
        """Fail as a Redis that cannot be reached."""
        raise ConnectionError("Redis is down")

    monkeypatch.setattr(moderation_notices, "send_mail", broken_send_mail)
    monkeypatch.setattr(moderation_notices, "send_sms", broken_send_sms)
    by_mail = UserFactory(email="mail@example.com")
    by_phone = UserFactory(email=None, phone="+33612345678")

    deliveries = await send_notice(_decision(), [by_mail, by_phone], fake_redis)

    assert [delivery.sent for delivery in deliveries] == [False, False]
    assert all("Insults in the comments" in d.text for d in deliveries)
