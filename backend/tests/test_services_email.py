from unittest.mock import AsyncMock, patch

import pytest

from fanfaron.i18n import DEFAULT_LOCALE
from fanfaron.services import email as email_service
from fanfaron.services.email import SMTP_TIMEOUT, send_email, send_otp_email


@pytest.mark.asyncio
async def test_send_email_debug_mode():
    """In debug, sending an e-mail reports success without an SMTP server."""
    with patch("fanfaron.services.email.settings") as mock_settings:
        mock_settings.debug = True
        mock_settings.smtp_user = ""

        result = await send_email("test@example.com", "Subject", "Body")

    assert result is True


@pytest.mark.asyncio
async def test_send_email_relays_without_credentials():
    """An empty SMTP user relays anyway: only DEBUG decides to mock."""
    with (
        patch("fanfaron.services.email.settings") as mock_settings,
        patch(
            "fanfaron.services.email.aiosmtplib.send", new_callable=AsyncMock
        ) as mock_send,
    ):
        mock_settings.debug = False
        mock_settings.smtp_user = ""
        mock_settings.smtp_password = ""
        mock_settings.smtp_host = "relay.example.com"
        mock_settings.smtp_port = 25
        mock_settings.smtp_from = "noreply@example.com"

        result = await send_email("test@example.com", "Subject", "Body")

    assert result is True
    kwargs = mock_send.await_args.kwargs
    assert kwargs["hostname"] == "relay.example.com"
    assert kwargs["port"] == 25
    assert kwargs["username"] is None
    assert kwargs["start_tls"] is False


@pytest.mark.asyncio
async def test_send_email_sets_the_reply_to():
    """With `reply_to`, an answer goes to that address; without, the mail has
    no Reply-To."""
    with (
        patch("fanfaron.services.email.settings") as mock_settings,
        patch(
            "fanfaron.services.email.aiosmtplib.send", new_callable=AsyncMock
        ) as mock_send,
    ):
        mock_settings.debug = False
        mock_settings.smtp_user = ""
        mock_settings.smtp_password = ""
        mock_settings.smtp_from = "noreply@example.com"

        await send_email(
            "a@example.com", "Subject", "Body", reply_to="team@example.com"
        )
        await send_email("b@example.com", "Subject", "Body")

    replied, plain = (call.args[0] for call in mock_send.await_args_list)
    assert replied["Reply-To"] == "team@example.com"
    assert plain["Reply-To"] is None


@pytest.mark.asyncio
@pytest.mark.parametrize("line_break", ["\r\n", "\u2028", "\x85", "\x0b"])
async def test_send_email_puts_a_subject_on_one_line(line_break):
    """A line break in the subject, from a band name, becomes a space: the
    mail still leaves."""
    with (
        patch("fanfaron.services.email.settings") as mock_settings,
        patch(
            "fanfaron.services.email.aiosmtplib.send", new_callable=AsyncMock
        ) as mock_send,
    ):
        mock_settings.debug = False
        mock_settings.smtp_from = "noreply@example.com"

        sent = await send_email("a@example.com", f"Join Bad{line_break}Band", "Body")

    assert sent is True
    assert mock_send.await_args.args[0]["Subject"] == "Join Bad Band"


@pytest.mark.asyncio
async def test_send_email_real_smtp_success():
    """With credentials, the e-mail goes out over STARTTLS with a Message-ID."""
    with (
        patch("fanfaron.services.email.settings") as mock_settings,
        patch(
            "fanfaron.services.email.aiosmtplib.send", new_callable=AsyncMock
        ) as mock_send,
    ):
        mock_settings.debug = False
        mock_settings.smtp_user = "user"
        mock_settings.smtp_password = "pass"
        mock_settings.smtp_host = "smtp.example.com"
        mock_settings.smtp_port = 587
        mock_settings.smtp_from = "noreply@example.com"

        result = await send_email("test@example.com", "Subject", "Body")

    assert result is True
    mock_send.assert_awaited_once()
    kwargs = mock_send.await_args.kwargs
    assert kwargs["hostname"] == "smtp.example.com"
    assert kwargs["port"] == 587
    assert kwargs["username"] == "user"
    assert kwargs["password"] == "pass"
    assert kwargs["start_tls"] is True
    assert kwargs["timeout"] == SMTP_TIMEOUT
    sent = mock_send.await_args.args[0]
    assert sent["Date"]
    assert "@example.com>" in sent["Message-ID"]


@pytest.mark.asyncio
async def test_send_email_real_smtp_failure():
    """An SMTP error makes the send report failure instead of raising."""
    with (
        patch("fanfaron.services.email.settings") as mock_settings,
        patch(
            "fanfaron.services.email.aiosmtplib.send",
            new_callable=AsyncMock,
            side_effect=Exception("SMTP error"),
        ),
    ):
        mock_settings.debug = False
        mock_settings.smtp_user = "user"
        mock_settings.smtp_password = "pass"
        mock_settings.smtp_host = "smtp.example.com"
        mock_settings.smtp_port = 587
        mock_settings.smtp_from = "noreply@example.com"

        result = await send_email("test@example.com", "Subject", "Body")

    assert result is False


@pytest.mark.asyncio
async def test_send_email_smtp_without_auth():
    """No auth when the password is empty: username/password None, no STARTTLS."""
    with (
        patch("fanfaron.services.email.settings") as mock_settings,
        patch(
            "fanfaron.services.email.aiosmtplib.send", new_callable=AsyncMock
        ) as mock_send,
    ):
        mock_settings.debug = False
        mock_settings.smtp_user = "user"
        mock_settings.smtp_password = ""
        mock_settings.smtp_host = "smtp.example.com"
        mock_settings.smtp_port = 25
        mock_settings.smtp_from = "noreply@example.com"

        result = await send_email("test@example.com", "Subject", "Body")

    assert result is True
    kwargs = mock_send.await_args.kwargs
    assert kwargs["username"] is None
    assert kwargs["password"] is None
    assert kwargs["start_tls"] is False


@pytest.mark.asyncio
async def test_send_otp_email():
    """The login e-mail has the band name in its subject and the code in its body."""
    with patch("fanfaron.services.email.send_email") as mock_send:
        mock_send.return_value = True

        result = await send_otp_email("test@example.com", "123456", "Ma Fanfare")

    assert result is True
    mock_send.assert_called_once()
    args = mock_send.call_args
    assert args[0][0] == "test@example.com"
    assert "Ma Fanfare" in args[0][1]  # Subject
    assert "123456" in args[0][2]  # Body


@pytest.mark.asyncio
async def test_send_otp_email_localized_fr():
    """The login e-mail is written in French when the locale is French."""
    with patch("fanfaron.services.email.send_email") as mock_send:
        mock_send.return_value = True

        await send_otp_email("test@example.com", "123456", "Ma Fanfare", "fr")

    subject, body = mock_send.call_args[0][1], mock_send.call_args[0][2]
    assert "Votre code de connexion" in subject
    assert "Ce code est valable" in body
    assert "123456" in body


@pytest.mark.asyncio
async def test_send_email_carries_text_then_html():
    """Clients that only read text get the first part; the others pick HTML."""
    with (
        patch("fanfaron.services.email.settings") as mock_settings,
        patch(
            "fanfaron.services.email.aiosmtplib.send", new_callable=AsyncMock
        ) as mock_send,
    ):
        mock_settings.debug = False
        mock_settings.smtp_user = ""
        mock_settings.smtp_password = ""
        mock_settings.smtp_from = "noreply@example.com"

        await send_email("a@example.com", "Subject", "Body", "<p>Body</p>")

    sent = mock_send.await_args.args[0]
    assert sent.get_content_type() == "multipart/alternative"
    parts = [part.get_content_type() for part in sent.iter_parts()]
    assert parts == ["text/plain", "text/html"]


@pytest.mark.asyncio
async def test_send_email_debug_saves_the_html(tmp_path):
    """In debug, with a preview folder, the HTML version is written there."""
    with patch("fanfaron.services.email.settings") as mock_settings:
        mock_settings.debug = True
        mock_settings.mail_preview_dir = tmp_path / "mail"

        await send_email("a@example.com", "Subject", "Body", "<p>Body</p>")

    (saved,) = (tmp_path / "mail").iterdir()
    assert saved.read_text() == "<p>Body</p>"


@pytest.mark.asyncio
async def test_send_email_debug_without_a_preview_folder_writes_nothing(tmp_path):
    """No folder set, as in the e2e runs: nothing piles up anywhere."""
    with (
        patch("fanfaron.services.email.settings") as mock_settings,
        patch("fanfaron.services.email._save_preview") as save,
    ):
        mock_settings.debug = True
        mock_settings.mail_preview_dir = None

        result = await send_email("a@example.com", "S", "Body", "<p>Body</p>")

    assert result is True
    save.assert_not_called()


@pytest.mark.asyncio
async def test_send_email_debug_survives_a_preview_it_cannot_write(tmp_path):
    """A preview that cannot be written does not fail the send."""
    blocker = tmp_path / "file"
    blocker.write_text("")
    with patch("fanfaron.services.email.settings") as mock_settings:
        mock_settings.debug = True
        mock_settings.mail_preview_dir = blocker / "mail"

        result = await send_email("a@example.com", "S", "Body", "<p>Body</p>")

    assert result is True


@pytest.mark.asyncio
async def test_send_otp_email_html_shows_the_code_and_escapes_the_name():
    """The code is in the HTML, and a name with markup stays text."""
    with patch("fanfaron.services.email.send_email") as mock_send:
        mock_send.return_value = True

        await send_otp_email("a@example.com", "123456", "<b>Band</b>", "fr")

    html = mock_send.call_args[0][3]
    assert '<html lang="fr">' in html
    assert ">123456</p>" in html
    assert "&lt;b&gt;Band&lt;/b&gt;" in html
    assert "<b>Band</b>" not in html


def test_render_html_marks_an_unknown_locale_as_the_default():
    """The texts fall back to the default language, and so does `lang`."""
    html = email_service.render_html(
        "login_code.html",
        locale="ja",
        subject="S",
        preheader="P",
        text={
            "greeting": "",
            "intro": "",
            "validity": "",
            "ignore": "",
            "footer": "",
        },
        code="1",
    )
    assert f'<html lang="{DEFAULT_LOCALE}">' in html
