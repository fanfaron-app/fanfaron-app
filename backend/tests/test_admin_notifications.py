"""The backoffice page that lists each push notification."""

import ast
from html import unescape
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from httpx2 import ASGITransport, AsyncClient

from fanfaron.config import settings
from fanfaron.i18n import SUPPORTED_LOCALES
from fanfaron.main import app
from fanfaron.services import notification_kinds
from fanfaron.services.notification_kinds import KINDS
from fanfaron.services.notification_samples import BAND, SAMPLES
from fanfaron.services.notifications import render_body

NOTIFICATIONS = "/admin/notifications"
PACKAGE = Path(notification_kinds.__file__).parent.parent


@pytest.fixture
async def client():
    """A client of the backoffice."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as ac:
        yield ac


def test_every_kind_has_a_sample():
    """The backoffice can show each notification the app sends."""
    assert set(SAMPLES) == set(KINDS)


def test_every_kind_is_sent():
    """Each kind of the catalogue is used by the app, so the catalogue lists
    no notification the app no longer sends."""
    used = set()
    for path in PACKAGE.rglob("*.py"):
        if path.name in {"notification_kinds.py", "notification_samples.py"}:
            continue

        tree = ast.parse(path.read_text())
        used.update(node.id for node in ast.walk(tree) if isinstance(node, ast.Name))

    constants = {
        name
        for name, value in vars(notification_kinds).items()
        if isinstance(value, notification_kinds.NotificationKind)
    }
    assert constants == {name.upper() for name in KINDS}
    assert constants <= used


@pytest.mark.parametrize("name", KINDS)
@pytest.mark.parametrize("locale", SUPPORTED_LOCALES)
async def test_every_notification_shows_in_every_language(client, name, locale):
    """Each notification renders with its made-up values, in each language."""
    response = await client.get(NOTIFICATIONS, params={"kind": name, "locale": locale})

    assert response.status_code == 200
    page = unescape(response.text)
    kind = KINDS[name]
    assert f"{BAND} · {kind.title.render(locale)}" in page
    tz = ZoneInfo(settings.default_user_timezone)
    assert render_body(SAMPLES[name], locale, tz) in page


async def test_the_list_says_what_mutes_each_notification(client):
    """A personal notification is always sent; the others name their toggle,
    and say when the app waits before it sends them."""
    response = await client.get(NOTIFICATIONS, headers={"Accept-Language": "fr"})

    page = unescape(response.text)
    row = page.split('data-notification="role_changed"')[1].split("</tr>")[0]
    assert "Aucun\u00a0: toujours envoyée" in row
    row = page.split('data-notification="event_cancelled"')[1].split("</tr>")[0]
    assert "Événements" in row
    assert "30 secondes" in row


async def test_an_unknown_choice_shows_the_first_notification_in_french(client):
    """A notification or a language the page does not know falls back to the
    first notification, in French."""
    response = await client.get(NOTIFICATIONS, params={"kind": "nope", "locale": "xx"})

    first = next(iter(KINDS))
    assert f'value="{first}" selected' in response.text
    assert 'value="fr" selected' in response.text
