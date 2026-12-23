"""The backoffice page that shows each mail and sends one as a test."""

from html import unescape
from unittest.mock import AsyncMock, patch

import fakeredis.aioredis
import pytest
from httpx2 import ASGITransport, AsyncClient

from fanfaron.admin import _mail_labels
from fanfaron.config import settings
from fanfaron.i18n import SUPPORTED_LOCALES
from fanfaron.main import app
from fanfaron.services.mail_samples import BAND, CODE, SAMPLES

MAILS = "/admin/mails"


@pytest.fixture
async def client(monkeypatch):
    """A client posting from the backoffice itself, with a fake Redis."""
    redis = fakeredis.aioredis.FakeRedis()

    async def fake_get_redis(_request):
        """The fake Redis, whatever the request."""
        return redis

    monkeypatch.setattr("fanfaron.admin.get_redis", fake_get_redis)
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"Sec-Fetch-Site": "same-origin"},
    ) as ac:
        yield ac


async def _send(client: AsyncClient, **form: str):
    """Send the test form of a mail with a fresh token."""
    page = await client.get(MAILS, params={"mail": form.get("mail", "")})
    token = page.text.split('name="token" value="')[1].split('"')[0]
    return await client.post(MAILS, data={"token": token, **form})


@pytest.mark.parametrize("name", SAMPLES)
@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
async def test_every_mail_shows_in_every_language(client, name, locale):
    """Each mail renders with its made-up values, in each language."""
    response = await client.get(MAILS, params={"mail": name, "locale": locale})

    assert response.status_code == 200
    mail = SAMPLES[name](locale)
    assert unescape(response.text).count(mail.subject) >= 1
    assert (mail.html is not None) == ("srcdoc=" in response.text)


async def test_the_html_stays_inside_its_sandbox(client):
    """The mail's HTML is escaped into srcdoc, never set in the page."""
    response = await client.get(MAILS, params={"mail": "login_code"})

    assert 'srcdoc="&lt;' in response.text
    assert 'sandbox=""' in response.text
    assert CODE in response.text


async def test_an_unknown_choice_shows_the_first_mail_in_french(client):
    """A mail or a language the page does not know falls back to the first
    mail, in French."""
    response = await client.get(MAILS, params={"mail": "nope", "locale": "xx"})

    first = next(iter(SAMPLES))
    assert f'value="{first}" selected' in response.text
    assert 'value="fr" selected' in response.text


async def test_the_team_sends_a_mail_as_a_test(client, monkeypatch):
    """The mail picked goes to the address typed, in the language picked."""
    monkeypatch.setattr(settings, "debug", False)
    with patch(
        "fanfaron.services.email.send_email", new=AsyncMock(return_value=True)
    ) as send:
        response = await _send(
            client, mail="invitation", locale="de", to=" Team@Example.com "
        )

    assert "Mail sent to Team@example.com." in response.text
    to, subject, _text, html, _reply_to = send.await_args.args
    assert to == "Team@example.com"
    assert subject == SAMPLES["invitation"]("de").subject
    assert BAND in html


async def test_a_bad_address_sends_nothing(client):
    """An address that is not one is refused."""
    with patch("fanfaron.services.email.send_email", new=AsyncMock()) as send:
        response = await _send(client, mail="invitation", locale="fr", to="nobody")

    assert "Type an e-mail address." in response.text
    send.assert_not_awaited()


async def test_a_failed_send_is_told(client):
    """The relay refusing the mail shows an error."""
    with patch("fanfaron.services.email.send_email", new=AsyncMock(return_value=False)):
        response = await _send(
            client, mail="invitation", locale="fr", to="team@example.com"
        )

    assert "The mail could not be sent." in response.text


async def test_a_form_sent_twice_sends_once(client):
    """Reloading the result page does not send the mail again."""
    with patch(
        "fanfaron.services.email.send_email", new=AsyncMock(return_value=True)
    ) as send:
        page = await client.get(MAILS)
        token = page.text.split('name="token" value="')[1].split('"')[0]
        form = {
            "token": token,
            "mail": "invitation",
            "locale": "fr",
            "to": "team@example.com",
        }
        await client.post(MAILS, data=form)
        again = await client.post(MAILS, data=form)

    assert "already sent" in again.text
    assert send.await_count == 1


def test_every_mail_has_a_name():
    """The page lists every mail by a name of its own."""
    assert _mail_labels().keys() == SAMPLES.keys()


async def test_in_debug_mode_the_mail_only_goes_to_the_logs(client, monkeypatch):
    """Debug mode says the mail was not really sent."""
    monkeypatch.setattr(settings, "debug", True)
    response = await _send(
        client, mail="invitation", locale="fr", to="team@example.com"
    )

    assert "only went to the logs" in response.text


async def test_the_form_says_which_mail_it_sends(client):
    """The send form names the mail and the language shown."""
    response = await client.get(MAILS, params={"mail": "invitation", "locale": "de"})

    assert "Sends “Invitation to a band” in allemand" in unescape(response.text)
