from datetime import UTC, datetime

import pytest
from sqladmin.exceptions import ModelValidationError
from sqlalchemy import inspect
from starlette.datastructures import FormData

from fanfaron.admin import (
    APP_ONLY_COLUMNS,
    FIXED_AFTER_CREATION,
    BackofficeView,
    EventAdmin,
    FanfareAdmin,
    UserAdmin,
)
from fanfaron.models import Event, Fanfare, User
from fanfaron.team_time import PARIS


def _views(base=BackofficeView):
    """Every backoffice view, including the subclasses of a view. A base with
    no model of its own is not a view."""
    for view in base.__subclasses__():
        if hasattr(view, "model"):
            yield view

        yield from _views(view)


VIEWS = list(_views())


def _fields(form):
    """The names of a form's fields."""
    return {field.name for field in form()}


def _relations(form, view):
    """The relations a form offers."""
    relations = inspect(view.model).relationships.keys()
    return {field.name for field in form() if field.name in relations}


@pytest.mark.parametrize(
    "view", [view for view in VIEWS if view.can_create], ids=lambda view: view.__name__
)
async def test_creation_forms_search_their_relations(view):
    """A creation form never lists a whole table: each relation is searched.
    It has no field for the columns only the app sets."""
    form = await view().scaffold_form(view.form_create_rules)

    assert _relations(form, view) == set(view.form_ajax_refs)
    assert _fields(form) & set(APP_ONLY_COLUMNS) == set()


@pytest.mark.parametrize(
    "view", [view for view in VIEWS if view.can_edit], ids=lambda view: view.__name__
)
async def test_edit_forms_offer_no_relation(view):
    """An edit form cannot move a row to another band, event or account, nor
    change what the app alone writes or what shared links rely on."""
    form = await view().scaffold_form(view.form_edit_rules)

    assert _relations(form, view) == set()
    assert _fields(form) & {*APP_ONLY_COLUMNS, *FIXED_AFTER_CREATION} == set()


async def test_datetimes_are_typed_at_paris_time():
    """A datetime shows and reads at Paris time, and says so: the lists show
    Paris time too. The app stores it in UTC."""
    form = await EventAdmin().scaffold_form(EventAdmin.form_edit_rules)

    shown = form(data={"start_date": datetime(2026, 7, 1, 18, 30, tzinfo=UTC)})
    assert shown.start_date.data == datetime(2026, 7, 1, 20, 30)
    assert shown.start_date.description == "Europe/Paris"

    typed = form(formdata=FormData([("start_date", "2026-12-24 20:00:00")]))
    assert typed.start_date.data == datetime(2026, 12, 24, 20, 0, tzinfo=PARIS)
    assert typed.start_date.data.astimezone(UTC) == datetime(
        2026, 12, 24, 19, 0, tzinfo=UTC
    )


def test_lists_show_datetimes_at_paris_time():
    """A list and a detail page show the hour the form shows."""
    view = EventAdmin()
    moment = datetime(2026, 7, 1, 18, 30, tzinfo=UTC)

    assert view._default_formatter(moment) == "Jul 1, 2026, 20:30"
    assert view._default_formatter_detail(moment) == "Jul 1, 2026, 20:30"


@pytest.mark.parametrize(
    ("all_day", "typed", "stored"),
    [
        (
            True,
            datetime(2026, 12, 24, 0, 0, tzinfo=PARIS),
            datetime(2026, 12, 24, tzinfo=UTC),
        ),
        (
            True,
            datetime(2026, 7, 1, 2, 0, tzinfo=PARIS),
            datetime(2026, 7, 1, tzinfo=UTC),
        ),
        (
            False,
            datetime(2026, 12, 24, 0, 0, tzinfo=PARIS),
            datetime(2026, 12, 23, 23, 0, tzinfo=UTC),
        ),
    ],
)
async def test_an_all_day_event_keeps_the_days_typed(all_day, typed, stored):
    """The day typed for an all-day event is stored at 00:00 UTC, as the app
    stores it, whatever hour the form showed. A timed event keeps its hour."""
    data = {"all_day": all_day, "start_date": typed, "end_date": None}
    await EventAdmin().on_model_change(data, Event(), False, None)

    assert data["start_date"] == stored
    assert data["end_date"] is None


def test_an_all_day_event_shows_its_days():
    """An all-day event shows its days, a timed one its hour at Paris time."""
    view = EventAdmin()
    start = datetime(2026, 7, 1, tzinfo=UTC)
    all_day = Event(start_date=start, end_date=None, all_day=True)
    timed = Event(start_date=start, end_date=None, all_day=False)

    assert view._list_formatters["start_date"](all_day, "start_date") == "Jul 1, 2026"
    assert view._list_formatters["end_date"](all_day, "end_date") == ""
    assert (
        view._list_formatters["start_date"](timed, "start_date") == "Jul 1, 2026, 02:00"
    )


@pytest.mark.parametrize(
    ("typed", "stored"),
    [
        (
            {"email": " Nadia.Durand@Example.COM ", "phone": "06 12 34 56 78"},
            {"email": "nadia.durand@example.com", "phone": "+33612345678"},
        ),
        ({"email": "", "phone": None}, {"email": None, "phone": None}),
        ({"name": "Nadia"}, {"name": "Nadia"}),
    ],
)
async def test_an_account_keeps_the_email_and_phone_the_app_signs_in_with(
    typed, stored
):
    """The backoffice stores an email in lower case and a phone in E.164, as
    the app does. An empty field stores nothing, and a missing one is left
    alone."""
    await UserAdmin().on_model_change(typed, User(), True, None)

    assert typed == stored


@pytest.mark.parametrize(
    "typed",
    [
        {"email": "not an address"},
        {"email": "0612345678"},
        {"phone": "12"},
        {"phone": "nadia@example.com"},
    ],
)
async def test_an_account_refuses_an_invalid_email_or_phone(typed):
    """An email or a phone the app could not sign in with is refused."""
    with pytest.raises(ModelValidationError) as error:
        await UserAdmin().on_model_change(typed, User(), False, None)

    assert set(error.value.field_errors) == set(typed)


async def test_an_account_keeps_an_identifier_left_as_it_was():
    """An edit keeps an email or a phone left as it was, even one the app
    would refuse, such as those of a demo musician."""
    account = User(email="Ines@demo.invalid", phone="+33639980001")
    typed = {"email": "Ines@demo.invalid", "phone": "+33639980001", "name": "Inès"}

    await UserAdmin().on_model_change(typed, account, False, None)

    assert typed == {
        "email": "Ines@demo.invalid",
        "phone": "+33639980001",
        "name": "Inès",
    }


GIB = 1024**3


async def test_a_band_quota_is_shown_in_gigabytes():
    """The band's form shows its quota in gigabytes, and nothing when it has
    the quota every band has."""
    form = await FanfareAdmin().scaffold_form(FanfareAdmin.form_edit_rules)

    assert form(obj=Fanfare(storage_quota=12 * GIB)).storage_quota._value() == "12"
    assert form(obj=Fanfare()).storage_quota._value() == ""


@pytest.mark.parametrize(
    ("typed", "stored"), [("12", 12 * GIB), ("", None)], ids=["12 GB", "empty"]
)
async def test_a_band_quota_is_typed_in_gigabytes(typed, stored):
    """A quota is typed in whole gigabytes and stored in bytes. An empty field
    gives the band the quota every band has."""
    form = await FanfareAdmin().scaffold_form(FanfareAdmin.form_edit_rules)

    typed_form = form(formdata=FormData([("storage_quota", typed)]))

    assert typed_form.storage_quota.validate(typed_form)
    assert typed_form.storage_quota.data == stored


@pytest.mark.parametrize("typed", ["0", "-3", "1.5", "lots"])
async def test_a_band_quota_is_one_gigabyte_or_more(typed):
    """A quota under 1 GB or not a whole number is refused, and the field
    shows what was typed."""
    form = await FanfareAdmin().scaffold_form(FanfareAdmin.form_edit_rules)

    typed_form = form(formdata=FormData([("storage_quota", typed)]))

    assert not typed_form.storage_quota.validate(typed_form)
    assert typed_form.storage_quota.data is None
    assert typed_form.storage_quota._value() == typed


async def test_a_band_quota_is_kept_when_the_form_lacks_it():
    """A form sent without the field leaves the band's quota as it was."""
    form = await FanfareAdmin().scaffold_form(FanfareAdmin.form_edit_rules)

    typed_form = form(formdata=FormData([]), obj=Fanfare(storage_quota=2 * GIB))

    assert typed_form.storage_quota.data == 2 * GIB
