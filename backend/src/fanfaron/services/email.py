import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
from pathlib import Path

import aiosmtplib
from jinja2 import Environment, PackageLoader, StrictUndefined, select_autoescape
from markupsafe import Markup

from fanfaron.config import settings
from fanfaron.i18n import DEFAULT_LOCALE, SUPPORTED_LOCALES, Msg, Param

logger = logging.getLogger(__name__)

SMTP_TIMEOUT = 10
"""Seconds to wait for each answer of the mail server, where the library
waits a minute. A send takes a few answers."""

_OTP_SUBJECT = Msg("Your login code for {name}")
_OTP_TEXT = {
    "greeting": Msg("Hello,"),
    "intro": Msg("Your login code for {name} is:"),
    "validity": Msg("This code is valid for {minutes} minutes."),
    "ignore": Msg("If you didn't request this code, please ignore this email."),
    "footer": Msg(
        "You get this email because someone asked to sign in with this address on"
    ),
}

_templates = Environment(
    loader=PackageLoader("fanfaron", "email_templates"),
    autoescape=select_autoescape(["html"]),
    undefined=StrictUndefined,
)
# Mail clients ignore or strip a <style> block, so the templates set every
# style on the tag itself. These are the values they share. Markup keeps the
# quotes in the font lists as they are, inside style="…".
# The accent colors come from the app's palette in frontend/src/app.css. They
# are in hex because mail clients do not read oklch. The button is brass
# (primary-500) with night blue text (secondary-950), like the app's filled
# buttons. The header is night blue too. Links use the darker brass
# (primary-800) that the app uses for brass text. Update them here when the
# palette changes.
_templates.globals.update(
    font=Markup("-apple-system, 'Segoe UI', Roboto, Helvetica, Arial, sans-serif"),
    mono_font=Markup("'SFMono-Regular', Consolas, 'Liberation Mono', Menlo, monospace"),
    header_color="#1c2541",
    button_color="#f2b233",
    button_text_color="#1c2541",
    link_color="#8b5500",
    text_color="#1f2937",
    muted_color="#6b7280",
    page_color="#f1f3f6",
)


@dataclass(frozen=True)
class Mail:
    """A mail ready to send: its subject, its text, and its HTML if it has one.
    An answer goes to `reply_to` when it is set."""

    subject: str
    text: str
    html: str | None = None
    reply_to: str | None = None


def localize_texts(
    texts: Mapping[str, Msg], locale: str, **values: Param
) -> dict[str, str]:
    """Each text in the language, with the values filled in."""
    return {key: names.render(locale, **values) for key, names in texts.items()}


def render_html(
    template: str,
    *,
    locale: str,
    subject: str,
    preheader: str,
    text: Mapping[str, str],
    **context: object,
) -> str:
    """Render the HTML version of a mail. Every value is escaped."""
    return _templates.get_template(template).render(
        # The texts fall back to the default language for any other locale.
        lang=locale if locale in SUPPORTED_LOCALES else DEFAULT_LOCALE,
        subject=subject,
        preheader=preheader,
        text=text,
        app_url=settings.app_url,
        app_host=settings.app_host,
        **context,
    )


def _save_preview(folder: Path, html: str) -> None:
    """Write a mail's HTML where a developer can open it. Never fails a send."""
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S-%f")
    try:
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"{stamp}.html"
        path.write_text(html, encoding="utf-8")
    except OSError:
        logger.warning("Could not write the mail preview", exc_info=True)
        return

    logger.info("[MOCK EMAIL] HTML version: %s", path)


async def send_email(
    to: str,
    subject: str,
    body: str,
    html: str | None = None,
    reply_to: str | None = None,
) -> bool:
    """Send an email via SMTP (natively async, non-blocking).

    With `html`, the mail carries both versions and clients pick one: the text
    stays first, for those that only read text. With `reply_to`, an answer goes
    there rather than to the sender.
    """
    # `debug` alone, and never the presence of a credential: that cannot tell a
    # relay needing no account from a relay that is missing, and gating on
    # smtp_user is what had staging log [MOCK EMAIL] for months while its
    # deployment settings claimed it delivered. A misconfigured deployment now fails
    # visibly (False, and the OTP surfaces an error) instead of answering
    # "code sent" for a message nobody sent.
    if settings.debug:
        logger.info("[MOCK EMAIL] To %s: %s\n%s", to, subject, body)
        if html is not None and settings.mail_preview_dir is not None:
            _save_preview(settings.mail_preview_dir, html)

        return True

    # EmailMessage picks UTF-8 + a suitable transfer-encoding for non-ASCII
    # bodies/subjects on its own (localized mails carry accents).
    msg = EmailMessage()
    # A subject made from a user's input (a band name sent through the API)
    # can hold a line break, and the email package refuses in a header every
    # one that str.splitlines() knows.
    msg["Subject"] = " ".join(subject.splitlines())
    msg["From"] = settings.smtp_from
    msg["To"] = to
    if reply_to is not None:
        msg["Reply-To"] = reply_to

    msg["Date"] = formatdate(localtime=True)
    # Message-ID domain aligned with the From address (DMARC / spam filters).
    msg["Message-ID"] = make_msgid(domain=settings.smtp_from.split("@")[-1])
    msg.set_content(body)
    if html is not None:
        msg.add_alternative(html, subtype="html")

    use_auth = bool(settings.smtp_user and settings.smtp_password)
    try:
        await aiosmtplib.send(
            msg,
            hostname=settings.smtp_host,
            port=settings.smtp_port,
            username=settings.smtp_user if use_auth else None,
            password=settings.smtp_password if use_auth else None,
            start_tls=use_auth,
            timeout=SMTP_TIMEOUT,
        )
        return True
    except Exception:
        logger.exception("Failed to send email to %s", to)
        return False


async def send_mail(to: str, mail: Mail) -> bool:
    """Send a mail built by one of the `*_mail` functions."""
    return await send_email(to, mail.subject, mail.text, mail.html, mail.reply_to)


def login_code_mail(code: str, fanfare_name: str, locale: str) -> Mail:
    """The mail that carries a login code, in the given language."""
    subject = _OTP_SUBJECT.render(locale, name=fanfare_name)
    text = localize_texts(
        _OTP_TEXT, locale, name=fanfare_name, minutes=settings.otp_ttl_minutes
    )
    body = (
        f"{text['greeting']}\n\n{text['intro']} {code}\n\n"
        f"{text['validity']}\n\n{text['ignore']}\n"
    )
    html = render_html(
        "login_code.html",
        locale=locale,
        subject=subject,
        preheader=f"{code} · {text['validity']}",
        text=text,
        code=code,
    )
    return Mail(subject, body, html)


async def send_otp_email(
    to: str, code: str, fanfare_name: str, locale: str = "en"
) -> bool:
    """Send the OTP login code by email, localized to the given locale."""
    return await send_mail(to, login_code_mail(code, fanfare_name, locale))
