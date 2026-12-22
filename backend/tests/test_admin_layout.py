import re
from pathlib import Path

import sqladmin
from httpx2 import ASGITransport, AsyncClient

from fanfaron.admin import (
    BRAND_DIR,
    TEMPLATES_DIR,
    BandCoverView,
    BillingProfileAdmin,
    EventAdmin,
    InvoiceAdmin,
    MandateAdmin,
    PaymentAdmin,
    PricesView,
    SubscriptionAdmin,
    SubscriptionAmountAdmin,
    TermsAcceptanceAdmin,
)
from fanfaron.main import app

REPO = Path(__file__).resolve().parents[2]
UPSTREAM_BRAND = """        <a href="{{ url_for('admin:index') }}">
          {% if admin.logo_url %}
          <img src="{{ admin.logo_url }}" width="{{ admin.logo_width }}" height="{{ admin.logo_height }}" alt="{{ admin.title }}" class="navbar-brand-logo" />
          {% else %}
          <h3>{{ admin.title }}</h3>
          {% endif %}
        </a>"""
OUR_BRAND = """        <a href="{{ url_for('admin:index') }}" class="d-flex align-items-center gap-2">
          <img src="{{ admin.logo_url }}" width="{{ admin.logo_width }}" height="{{ admin.logo_height }}" alt="" />
          <h3 class="m-0">{{ admin.title }}</h3>
        </a>"""
BILLING_VIEWS = (
    BandCoverView,
    SubscriptionAdmin,
    SubscriptionAmountAdmin,
    PaymentAdmin,
    InvoiceAdmin,
    MandateAdmin,
    BillingProfileAdmin,
    TermsAcceptanceAdmin,
    PricesView,
)
UPSTREAM_LANG = '<html lang="en">'
OUR_LANG = '<html lang="{{ get_locale() }}">'
UPSTREAM_MENU = "{% from 'sqladmin/_macros.html' import display_menu %}"
OUR_MENU = "{% from 'menu.html' import display_menu %}"


def test_the_layout_follows_sqladmin_but_for_the_brand_and_the_menu():
    """Our layout is sqladmin's, with the icon beside the title and our menu.
    When an upgrade changes sqladmin's, this fails until our copy follows."""
    upstream = (
        Path(sqladmin.__file__).parent / "templates" / "sqladmin" / "layout.html"
    ).read_text()
    ours = (TEMPLATES_DIR / "sqladmin" / "layout.html").read_text()

    assert UPSTREAM_BRAND in upstream
    assert UPSTREAM_MENU in upstream
    assert ours.split("#}\n", 1)[1] == upstream.replace(
        UPSTREAM_BRAND, OUR_BRAND
    ).replace(UPSTREAM_MENU, OUR_MENU)


def test_the_base_follows_sqladmin_but_for_the_language():
    """Our base is sqladmin's, with the language the page is shown in."""
    upstream = (
        Path(sqladmin.__file__).parent / "templates" / "sqladmin" / "base.html"
    ).read_text()
    ours = (TEMPLATES_DIR / "sqladmin" / "base.html").read_text()

    assert UPSTREAM_LANG in upstream
    assert ours.split("#}\n", 1)[1] == upstream.replace(UPSTREAM_LANG, OUR_LANG)


def test_the_icon_is_the_app_icon():
    """The backend's copy of the icon matches the frontend's."""
    frontend = REPO / "frontend" / "static" / "icon.svg"

    assert (BRAND_DIR / "icon.svg").read_bytes() == frontend.read_bytes()


async def test_the_backoffice_shows_the_icon_beside_its_title(
    monkeypatch, db_session_maker
):
    """Every page shows the icon and the title, and the icon is served."""
    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        page = await client.get("/admin/found-band")
        icon = await client.get("/admin/brand/icon.svg")

    assert (
        '<img src="/admin/brand/icon.svg" width="32" height="32" alt="" />' in page.text
    )
    assert '<h3 class="m-0">Fanfare Admin</h3>' in page.text
    assert '<link rel="icon" href="/admin/brand/icon.svg">' in page.text
    assert icon.status_code == 200
    assert icon.headers["content-type"] == "image/svg+xml"


async def test_the_menu_shows_each_group_unfolded(monkeypatch, db_session_maker):
    """Each group is a heading with its views below, in the order of the
    groups, and no group is a dropdown."""
    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        page = await client.get("/admin/found-band")

    groups = re.findall(r'data-menu-group="([^"]+)"', page.text)
    assert groups == [
        "Bands",
        "Agenda",
        "Repertoire",
        "Announcements",
        "Expenses",
        "Billing",
        "Accounts",
        "App",
    ]
    assert (
        "dropdown-toggle"
        not in page.text.split('id="navbar-menu"')[1].split("</nav>")[0]
    )
    menu = page.text.split('data-menu-group="Billing"')[1].split("data-menu-group")[0]
    assert "Band cover" in menu


async def test_the_menu_and_titles_follow_the_language_of_the_browser(
    monkeypatch, db_session_maker
):
    """A French browser gets the groups, the views and the page titles in
    French. The next English browser gets them in English again."""
    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    monkeypatch.setattr(EventAdmin, "session_maker", db_session_maker)
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        french = await client.get(
            "/admin/event/list", headers={"Accept-Language": "fr-FR,fr;q=0.9"}
        )
        english = await client.get(
            "/admin/event/list", headers={"Accept-Language": "en-US"}
        )

    groups = re.findall(r'data-menu-group="([^"]+)"', french.text)
    assert groups[:3] == ["Fanfares", "Agenda", "Répertoire"]
    assert "Couverture d’une fanfare" in french.text
    assert '<h3 class="card-title">Événements</h3>' in french.text
    assert "Créer Événement" in french.text

    assert re.findall(r'data-menu-group="([^"]+)"', english.text)[:3] == [
        "Bands",
        "Agenda",
        "Repertoire",
    ]
    assert '<h3 class="card-title">Events</h3>' in english.text


async def test_a_group_with_no_visible_view_shows_no_heading(
    monkeypatch, db_session_maker
):
    """A group whose views are all hidden leaves no empty heading."""
    monkeypatch.setattr("fanfaron.admin.async_session", db_session_maker)
    for view in BILLING_VIEWS:
        monkeypatch.setattr(view, "is_visible", lambda *_: False)

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        page = await client.get("/admin/found-band")

    assert 'data-menu-group="Billing"' not in page.text
    assert 'data-menu-group="Accounts"' in page.text
