"""The band's report over a period, as an ODS spreadsheet.

Made for the general meeting: one sheet of events for the activity report,
one sheet of expenses for the treasurer's report. Amounts are numbers and
dates are in the reader's time zone.
"""

import io
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from html import escape
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from babel import Locale as BabelLocale
from babel.dates import get_datetime_format, get_time_format, tokenize_pattern
from odfdo import Cell, Column, Document, Row, Style, Table
from sqlalchemy import ColumnElement, and_, func, or_
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import contains_eager, selectinload
from sqlmodel import col, select

from fanfaron.config import settings
from fanfaron.i18n import Msg, babel_code
from fanfaron.models import (
    Attendance,
    AttendanceStatus,
    ConfirmationStatus,
    Event,
    EventType,
    Expense,
    ExpenseStatus,
    Musician,
)
from fanfaron.models.event_type import event_label, event_type_label
from fanfaron.models.labels import loaded
from fanfaron.services.expense_categories import NO_CATEGORY, NO_EVENT_LABEL
from fanfaron.services.visibility import visible_name

MEDIA_TYPE = "application/vnd.oasis.opendocument.spreadsheet"

# What a cell of the report holds.
Value = str | int | Decimal | date | datetime | None

# How a column shows its values, and what its total row holds.
Kind = Literal["text", "day", "moment", "count", "money"]
Total = Literal["count", "sum"]


@dataclass(frozen=True)
class _Column:
    """A column of a sheet: its title, its width and how it shows values."""

    title: Msg
    width: str
    kind: Kind = "text"
    total: Total | None = None


_TOTAL = Msg("Total")

_EVENTS_SHEET = Msg("Events")

# The expense columns of the events sheet, left out when the band does not
# use expenses.
_EVENT_EXPENSE_COLUMNS = (
    _Column(
        Msg("Expenses"),
        "3cm",
        "count",
        "sum",
    ),
    _Column(
        Msg("Amount claimed"),
        "3.8cm",
        "money",
        "sum",
    ),
    _Column(
        Msg("Amount reimbursed"),
        "3.8cm",
        "money",
        "sum",
    ),
)

_EVENT_COLUMNS = (
    _Column(
        Msg("Start"),
        "3.6cm",
        "moment",
    ),
    _Column(
        Msg("End"),
        "3.6cm",
        "moment",
    ),
    _Column(
        Msg("Type"),
        "3cm",
    ),
    # The festival or the tour the event is part of: a column of its own, to
    # sort or filter by.
    _Column(
        Msg("Group"),
        "4cm",
    ),
    _Column(
        Msg("Event"),
        "5cm",
        total="count",
    ),
    _Column(
        Msg("Location"),
        "5cm",
    ),
    _Column(
        Msg("Status"),
        "2.6cm",
    ),
    _Column(
        Msg("Musicians present"),
        "3.6cm",
        "count",
    ),
    *_EVENT_EXPENSE_COLUMNS,
    _Column(
        Msg("Link"),
        "10cm",
    ),
)

_EVENT_STATUSES = {
    ConfirmationStatus.PENDING: Msg("Pending"),
    ConfirmationStatus.CONFIRMED: Msg("Confirmed"),
    ConfirmationStatus.CANCELLED: Msg("Cancelled"),
}

_EXPENSES_SHEET = Msg("Expenses")

_EXPENSE_COLUMNS = (
    # The event's day, or the purchase's for a claim with no event.
    _Column(
        Msg("Date"),
        "3.6cm",
        "day",
    ),
    _Column(
        Msg("Group"),
        "4cm",
    ),
    _Column(
        Msg("Event"),
        "4cm",
    ),
    _Column(
        Msg("Musician"),
        "4cm",
    ),
    _Column(
        Msg("Category"),
        "4cm",
    ),
    _Column(
        Msg("Details"),
        "6cm",
    ),
    _Column(
        Msg("Amount claimed"),
        "3.8cm",
        "money",
    ),
    _Column(
        Msg("Amount reimbursed"),
        "3.8cm",
        "money",
        "sum",
    ),
    _Column(
        Msg("Status"),
        "2.6cm",
    ),
    _Column(
        Msg("Decision date"),
        "3.4cm",
        "day",
    ),
    _Column(
        Msg("Board's note"),
        "5cm",
    ),
    _Column(
        Msg("Link"),
        "10cm",
    ),
)

_EXPENSE_STATUSES = {
    ExpenseStatus.PENDING: Msg("Pending"),
    ExpenseStatus.REIMBURSED: Msg("Settled"),
    ExpenseStatus.REFUSED: Msg("Refused"),
}


# Number formats, built from the CLDR patterns of the report's language: a
# date, a time and an amount read the way that language writes them.

# The ODF part for each field of a CLDR date or time pattern.
_ODF_FIELDS = {
    ("d", 1): "<number:day/>",
    ("d", 2): '<number:day number:style="long"/>',
    ("M", 1): "<number:month/>",
    ("M", 2): '<number:month number:style="long"/>',
    ("y", 1): '<number:year number:style="long"/>',
    ("y", 2): "<number:year/>",
    ("y", 4): '<number:year number:style="long"/>',
    ("H", 1): "<number:hours/>",
    ("H", 2): '<number:hours number:style="long"/>',
    ("h", 1): "<number:hours/>",
    ("h", 2): '<number:hours number:style="long"/>',
    ("m", 1): "<number:minutes/>",
    ("m", 2): '<number:minutes number:style="long"/>',
    ("a", 1): "<number:am-pm/>",
}


def _odf_text(text: str) -> str:
    """Literal text in an ODF number style."""
    return f"<number:text>{escape(text)}</number:text>" if text else ""


def _odf_parts(pattern: str) -> str:
    """A CLDR date or time pattern, as the parts of an ODF date style."""
    return "".join(
        _ODF_FIELDS[value] if isinstance(value, tuple) else _odf_text(value)
        for _kind, value in tokenize_pattern(pattern)
    )


def _date_styles(locale: str) -> tuple[str, str]:
    """The parts of the day style, such as "6/1/2030", and of the moment
    style, such as "6/1/2030, 8:30 PM"."""
    code = babel_code(locale)
    day = _odf_parts(BabelLocale.parse(code).datetime_skeletons["yMd"].pattern)
    time = _odf_parts(get_time_format("short", locale=code).pattern)
    # How CLDR joins a day and a time, such as "{1}, {0}".
    joined = str(get_datetime_format("short", locale=code)).replace("'", "")
    moment = "".join(
        day if piece == "{1}" else time if piece == "{0}" else _odf_text(piece)
        for piece in re.split(r"(\{[01]\})", joined)
    )
    return day, moment


def _currency_style(locale: str) -> str:
    """The euros style: the symbol before or after the amount, as CLDR puts
    it. The style's language gives the separators. odfdo's own currency
    format has no part for positive amounts, and LibreOffice drops it."""
    code = babel_code(locale)
    babel_locale = BabelLocale.parse(code)
    language = f' number:language="{babel_locale.language}"'
    if babel_locale.territory:
        language += f' number:country="{babel_locale.territory}"'

    symbol = f"<number:currency-symbol{language}>€</number:currency-symbol>"
    # The positive pattern, such as "#,##0.00 ¤": a prefix, the number from
    # its first "#" to its last "0", a suffix.
    positive = babel_locale.currency_formats["standard"].pattern.split(";")[0]
    prefix = positive[: positive.index("#")]
    suffix = positive[positive.rindex("0") + 1 :]
    return (
        f'<number:currency-style style:name="euros"{language}>'
        + symbol.join(_odf_text(part) for part in prefix.split("¤"))
        + '<number:number number:decimal-places="2" number:min-decimal-places="2"'
        ' number:min-integer-digits="1" number:grouping="true"/>'
        + symbol.join(_odf_text(part) for part in suffix.split("¤"))
        + "</number:currency-style>"
    )


# The cell style of each kind of column, and the number format it uses.
_CELL_STYLES: dict[Kind, tuple[str, str]] = {
    "day": ("date", "day"),
    "moment": ("datetime", "moment"),
    "money": ("money", "euros"),
}


def period_bounds(start: date, end: date, tz: ZoneInfo) -> tuple[datetime, datetime]:
    """The instants a period of days covers, end day included, in a time zone.

    They come back in UTC, as the database stores them. A day near year 1 or
    9999 can fall outside the datetime range there: OverflowError.
    """
    return (
        datetime.combine(start, time.min, tz).astimezone(UTC),
        datetime.combine(end + timedelta(days=1), time.min, tz).astimezone(UTC),
    )


def in_period(since: datetime, until: datetime) -> ColumnElement[bool]:
    """Expenses decided in the period, or still pending at its end.

    A claim pending at the end of the period is a debt the accounts have to
    show, even when it was decided since. Its row then shows today's status.
    """
    decided = col(Expense.decided_at)
    return or_(
        and_(decided >= since, decided < until),
        and_(
            col(Expense.created_at) < until,
            or_(decided.is_(None), decided >= until),
        ),
    )


def file_name(slug: str, start: date, end: date) -> str:
    """The name the downloaded file gets."""
    return f"export-{slug}-{start}-{end}.ods"


def _cents(amount: int | None) -> Decimal | None:
    """An amount in cents, as euros."""
    return None if amount is None else Decimal(amount) / 100


def _local(moment: datetime | None, tz: ZoneInfo) -> datetime | None:
    """An instant as the reader's clock shows it. A sheet has no time zone."""
    return moment.astimezone(tz).replace(tzinfo=None) if moment else None


def _when(
    event: Event, moment: datetime | None, tz: ZoneInfo
) -> date | datetime | None:
    """A date of an event as the sheet shows it. An all-day event has a day and
    no time, and its day is the same in every time zone."""
    if moment is None:
        return None

    return moment.date() if event.all_day else _local(moment, tz)


def _group_name(event: Event) -> str:
    """The name of the group an event is part of, or nothing."""
    group = loaded(event, "group")
    return group.name if group is not None else ""


def _expense_day(expense: Expense, tz: ZoneInfo) -> date:
    """The day a claim goes by: its event's, or the purchase's."""
    event = expense.event
    if event is None:
        # The form and the deletion of an event both set it. The day the claim
        # was filed stands in should a row ever lack it.
        return expense.spent_on or expense.created_at.astimezone(tz).date()

    if event.all_day:
        return event.start_date.date()

    return event.start_date.astimezone(tz).date()


def _starts_in(since: datetime, until: datetime, tz: ZoneInfo) -> ColumnElement[bool]:
    """Events that start in the period. An all-day event starts on a UTC day,
    so that day is compared with the days of the period, not with its bounds
    in the reader's time zone."""
    first_day = datetime.combine(since.astimezone(tz).date(), time.min, UTC)
    day_after = datetime.combine(until.astimezone(tz).date(), time.min, UTC)
    start = col(Event.start_date)
    return or_(
        and_(~col(Event.all_day), start >= since, start < until),
        and_(Event.all_day, start >= first_day, start < day_after),
    )


async def _event_rows(
    session: AsyncSession,
    fanfare_id: UUID,
    since: datetime,
    until: datetime,
    slug: str,
    locale: str,
    tz: ZoneInfo,
) -> list[list[Value]]:
    """One row per event that starts in the period, with its expenses.

    The amounts cover all the expenses of the event, whenever they were
    decided: the cost of the event, not the cash spent in the period.
    """
    present = (
        select(func.count())
        .where(
            col(Attendance.event_id) == col(Event.id),
            col(Attendance.status) == AttendanceStatus.PRESENT,
        )
        .correlate(Event)
        .scalar_subquery()
    )
    claims = (
        select(
            col(Expense.event_id).label("event_id"),
            func.count().label("count"),
            func.sum(Expense.amount).label("claimed"),
            func.sum(Expense.reimbursed_amount).label("reimbursed"),
        )
        .join(Event, col(Expense.event_id) == col(Event.id))
        .where(
            col(Event.fanfare_id) == fanfare_id,
            _starts_in(since, until, tz),
        )
        .group_by(col(Expense.event_id))
        .subquery()
    )
    stmt = (
        select(Event, present, claims.c.count, claims.c.claimed)
        # SQLModel only overloads select() up to four entities.
        .add_columns(claims.c.reimbursed)
        .outerjoin(claims, claims.c.event_id == col(Event.id))
        .where(
            col(Event.fanfare_id) == fanfare_id,
            _starts_in(since, until, tz),
        )
        .order_by(col(Event.start_date))
        .options(selectinload(Event.group))
    )
    rows: list[list[Value]] = []
    for event, attending, count, claimed, reimbursed in await session.execute(stmt):
        rows.append(
            [
                _when(event, event.start_date, tz),
                _when(event, event.end_date, tz),
                event_type_label(EventType(event.event_type), locale)
                if event.event_type
                else "",
                _group_name(event),
                event_label(event, locale),
                event.location or "",
                _EVENT_STATUSES[ConfirmationStatus(event.confirmation_status)].render(
                    locale
                ),
                attending,
                count or 0,
                _cents(claimed or 0),
                _cents(reimbursed or 0),
                f"{settings.app_url}/fanfare/{slug}/events/{event.id}",
            ]
        )

    return rows


async def _expense_rows(
    session: AsyncSession,
    fanfare_id: UUID,
    since: datetime,
    until: datetime,
    slug: str,
    locale: str,
    tz: ZoneInfo,
) -> list[list[Value]]:
    """One row per expense of the period, by day."""
    stmt = (
        select(Expense)
        .outerjoin(Event, col(Expense.event_id) == col(Event.id))
        .options(
            selectinload(Expense.musician).selectinload(Musician.user),
            contains_eager(Expense.event).selectinload(Event.group),
            selectinload(Expense.category),
        )
        .where(col(Expense.fanfare_id) == fanfare_id, in_period(since, until))
        .order_by(col(Expense.created_at))
    )
    expenses: Sequence[Expense] = (await session.execute(stmt)).scalars().all()
    # Sorted here: a day comes from the event or from the claim, in the
    # reader's time zone.
    dated = sorted(
        ((_expense_day(expense, tz), expense) for expense in expenses),
        key=lambda pair: pair[0],
    )
    rows: list[list[Value]] = []
    for day, expense in dated:
        event = expense.event
        decided = expense.decided_at
        rows.append(
            [
                day,
                _group_name(event) if event else "",
                event_label(event, locale) if event else NO_EVENT_LABEL.render(locale),
                visible_name(expense.musician),
                expense.category.name
                if expense.category
                else NO_CATEGORY.render(locale),
                expense.comment or "",
                _cents(expense.amount),
                _cents(expense.reimbursed_amount),
                _EXPENSE_STATUSES[expense.status].render(locale),
                decided.astimezone(tz).date() if decided else None,
                expense.board_note or "",
                f"{settings.app_url}/fanfare/{slug}/expenses/{expense.id}",
            ]
        )

    return rows


def _insert_styles(document: Document, locale: str) -> None:
    """The number formats and cell styles the sheets use."""
    day, moment = _date_styles(locale)
    document.insert_style(_currency_style(locale), automatic=True)
    document.insert_style(
        f'<number:date-style style:name="day">{day}</number:date-style>',
        automatic=True,
    )
    document.insert_style(
        f'<number:date-style style:name="moment">{moment}</number:date-style>',
        automatic=True,
    )
    for name, data_style in _CELL_STYLES.values():
        # Style(data_style=…) leaves a table-cell style without the link.
        cell_style = Style("table-cell", name=name)
        cell_style.set_attribute("style:data-style-name", data_style)
        document.insert_style(cell_style, automatic=True)

    document.insert_style(
        Style("table-cell", name="bold", area="text", bold=True), automatic=True
    )


def _cell(value: Value, kind: Kind) -> Cell:
    """A cell that shows the value as its column does."""
    if value is None or value == "":
        return Cell()

    if kind == "money":
        return Cell(value, cell_type="currency", currency="EUR", style="money")

    # An all-day event has a day where the column holds a date and time.
    if kind == "moment" and not isinstance(value, datetime):
        kind = "day"

    if kind in _CELL_STYLES:
        return Cell(value, style=_CELL_STYLES[kind][0])

    return Cell(value)


def _total_cell(
    column: _Column, letter: str, rows: list[list[Value]], index: int
) -> Cell:
    """The cell of the total row under a column: a formula, with its result.

    An empty sheet gets a plain zero. Its range would hold the total itself.
    """
    function = "COUNTA" if column.total == "count" else "SUM"
    formula = f"of:={function}([.{letter}2:.{letter}{len(rows) + 1}])" if rows else None
    if column.total == "count":
        count = sum(1 for row in rows if row[index] not in (None, ""))
        return Cell(count, formula=formula)

    numbers = [value for row in rows if isinstance(value := row[index], int | Decimal)]
    total = sum(numbers, Decimal(0))
    if column.kind == "money":
        return Cell(
            total,
            cell_type="currency",
            currency="EUR",
            style="money",
            formula=formula,
        )

    return Cell(int(total), formula=formula)


def _sheet(
    key: str,
    title: str,
    columns: Sequence[_Column],
    rows: list[list[Value]],
    document: Document,
    locale: str,
) -> Table:
    """A sheet with a bold header row, the rows and a total row."""
    table = Table(title)
    for index, column in enumerate(columns):
        name = f"{key}{index}"
        document.insert_style(
            Style("table-column", name=name, width=column.width), automatic=True
        )
        table.append_column(Column(style=name))

    header = Row()
    for column in columns:
        header.append_cell(Cell(column.title.render(locale), style="bold"))

    table.append_row(header)

    for values in rows:
        row = Row()
        for value, column in zip(values, columns, strict=True):
            row.append_cell(_cell(value, column.kind))

        table.append_row(row)

    total = Row()
    total.append_cell(Cell(_TOTAL.render(locale), style="bold"))
    for index, column in enumerate(columns[1:], start=1):
        letter = chr(ord("A") + index)
        total.append_cell(
            _total_cell(column, letter, rows, index) if column.total else Cell()
        )

    table.append_row(total)
    return table


async def report(
    session: AsyncSession,
    fanfare_id: UUID,
    slug: str,
    since: datetime,
    until: datetime,
    locale: str,
    tz: ZoneInfo,
    *,
    with_expenses: bool,
) -> bytes:
    """The events of the period, then its expenses on a second sheet.

    A band that does not use expenses gets the events only, without their
    expense columns.
    """
    events = await _event_rows(session, fanfare_id, since, until, slug, locale, tz)
    event_columns: Sequence[_Column] = _EVENT_COLUMNS
    if not with_expenses:
        kept = [
            index
            for index, column in enumerate(_EVENT_COLUMNS)
            if column not in _EVENT_EXPENSE_COLUMNS
        ]
        event_columns = tuple(_EVENT_COLUMNS[index] for index in kept)
        events = [[row[index] for index in kept] for row in events]

    document = Document("spreadsheet")
    body = document.body
    body.clear()
    _insert_styles(document, locale)
    body.append(
        _sheet(
            "events",
            _EVENTS_SHEET.render(locale),
            event_columns,
            events,
            document,
            locale,
        )
    )
    if with_expenses:
        expenses = await _expense_rows(
            session, fanfare_id, since, until, slug, locale, tz
        )
        body.append(
            _sheet(
                "expenses",
                _EXPENSES_SHEET.render(locale),
                _EXPENSE_COLUMNS,
                expenses,
                document,
                locale,
            )
        )

    out = io.BytesIO()
    document.save(out)
    return out.getvalue()
