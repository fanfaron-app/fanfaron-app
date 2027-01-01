import {
    allDayOptions,
    dateFormat,
    formatDate,
    formatDayMonth,
    formatEventDay,
    formatTime,
} from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';

/** The dates of an event. An all-day event stores its first and last days at
 *  00:00 UTC, and has no last day when it takes a single day. */
export interface EventDates {
    start_date: string;
    end_date?: string | null;
    all_day?: boolean;
    /** When the event is over, when the API sends it. */
    ends_at?: string;
}

const DAY_MS = 24 * 60 * 60 * 1000;

/** How many days the board can restore an event it deleted. The server erases
 *  it after that (`event_restore_days` in the backend). */
const EVENT_RESTORE_DAYS = 7;

/** The last day to restore an event deleted now, in words. The server counts
 *  the days in Paris, wherever the device is. */
export function lastRestoreDay(now = new Date()): string {
    // This locale writes a date as 2027-03-01.
    const today = new Intl.DateTimeFormat('en-CA', {
        timeZone: 'Europe/Paris',
    }).format(now);
    const last = new Date(
        new Date(today).getTime() + EVENT_RESTORE_DAYS * DAY_MS,
    );
    return formatDayMonth(last.toISOString(), true);
}

/** The last day of an all-day event, when it takes more than one. */
function lastDay(event: EventDates): Date | null {
    if (!event.end_date) return null;
    const end = new Date(event.end_date);
    return end.getTime() > new Date(event.start_date).getTime() ? end : null;
}

/** Whether an event is still to come, as the server decides it: an all-day
 *  event stays upcoming until its last day is over. */
export function isUpcoming(event: EventDates, now = new Date()): boolean {
    if (event.all_day) {
        const last = new Date(event.end_date ?? event.start_date).getTime();
        return last > now.getTime() - DAY_MS;
    }
    return new Date(event.start_date).getTime() >= now.getTime();
}

/** When an event is over: the server's `ends_at` when the event carries it,
 *  else its rule worked out here. An all-day event ends with its last day,
 *  and a timed event without an end, or with an end that is not after its
 *  start, is taken to last a day. */
export function endsAt(event: EventDates): Date {
    if (event.ends_at) return new Date(event.ends_at);
    const start = new Date(event.start_date);
    if (event.all_day) {
        return new Date(
            new Date(event.end_date ?? event.start_date).getTime() + DAY_MS,
        );
    }
    const end = event.end_date ? new Date(event.end_date) : null;
    if (!end || end <= start) return new Date(start.getTime() + DAY_MS);
    return end;
}

/** Whether an event is over. Until then it is in the "upcoming" list, and
 *  its musicians can still answer, even once it has started. */
export function isOver(event: EventDates, now = new Date()): boolean {
    return endsAt(event).getTime() < now.getTime();
}

/** Whether an event has started and is not over, by the server's rule: the
 *  events both lists show. The feed's "going on" reads an all-day event by
 *  the reader's own day instead (`isOngoing`). */
export function isUnderway(event: EventDates, now = new Date()): boolean {
    return new Date(event.start_date) < now && !isOver(event, now);
}

/** When an event takes place, in short, for a list row: "Sat, Dec 5, 8:00 PM",
 *  "Sat, Dec 5 · All day" or "Fri, Dec 11 – Sun, Dec 13 · 3 days". */
export function formatEventWhen(event: EventDates): string {
    if (!event.all_day) return formatDate(event.start_date);
    return formatAllDay(event, {
        weekday: 'short',
        month: 'short',
        day: 'numeric',
    });
}

/** The day an event starts, in short, to tell it from its neighbours in a
 *  header: "Sat, Dec 5". The year shows when it is not this year's. */
export function eventShortDay(event: EventDates, now = new Date()): string {
    const allDay = event.all_day ?? false;
    const start = new Date(event.start_date);
    const year = allDay ? start.getUTCFullYear() : start.getFullYear();
    return formatEventDay(event.start_date, allDay, {
        weekday: 'short',
        month: 'short',
        day: 'numeric',
        ...(year === now.getFullYear() ? {} : { year: 'numeric' }),
    });
}

/** When an event takes place, in short but with its end: "Sat, Dec 5,
 *  8:00 – 11:00 PM". For a clash, where the end says whether both fit. An
 *  all-day event reads as in a list row. */
export function formatEventSpan(event: EventDates): string {
    if (event.all_day) return formatEventWhen(event);
    const format = dateFormat({
        weekday: 'short',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
    });
    const start = new Date(event.start_date);
    const end = timedEnd(event);
    return end ? format.formatRange(start, end) : format.format(start);
}

/** When an event takes place, in full, for its page and what is shared:
 *  "Saturday, December 5, 2026, 8:00 PM – 11:00 PM" or
 *  "Saturday, December 5, 2026 · All day". */
export function formatEventRange(event: EventDates): string {
    const options: Intl.DateTimeFormatOptions = {
        weekday: 'long',
        year: 'numeric',
        month: 'long',
        day: 'numeric',
    };
    if (event.all_day) return formatAllDay(event, options);
    const format = dateFormat({
        ...options,
        hour: '2-digit',
        minute: '2-digit',
    });
    const start = new Date(event.start_date);
    const end = timedEnd(event);
    if (!end) return format.format(start);
    return format.formatRange(start, end);
}

/** When an event takes place, split for the two lines of its page: the day in
 *  full, then the times, "All day" or the number of days. A timed event over
 *  several days keeps its range on the first line, with nothing under it. */
export function eventWhenLines(event: EventDates): {
    day: string;
    detail: string | null;
} {
    const options: Intl.DateTimeFormatOptions = {
        weekday: 'long',
        year: 'numeric',
        month: 'long',
        day: 'numeric',
    };
    if (event.all_day) {
        const format = dateFormat(allDayOptions(options));
        const start = new Date(event.start_date);
        const last = lastDay(event);
        if (!last)
            return { day: format.format(start), detail: m.events_allDay() };
        return {
            day: format.formatRange(start, last),
            detail: m.events_dayCount({
                count:
                    Math.round((last.getTime() - start.getTime()) / DAY_MS) + 1,
            }),
        };
    }
    const start = new Date(event.start_date);
    const end = timedEnd(event);
    // An end at midnight closes the day it follows, not the next one.
    if (end && !sameLocalDay(start, new Date(end.getTime() - 1))) {
        return { day: formatEventRange(event), detail: null };
    }
    const day = dateFormat(options).format(start);
    const times = dateFormat({ hour: '2-digit', minute: '2-digit' });
    if (!end) return { day, detail: times.format(start) };
    // Across midnight, a range would write both dates: join the two times.
    const detail = sameLocalDay(start, end)
        ? times.formatRange(start, end)
        : `${times.format(start)} – ${times.format(end)}`;
    return { day, detail };
}

/** The end of a timed event. An end that is not after the start counts as
 *  no end, as in `endsAt` and on the server. */
function timedEnd(event: EventDates): Date | null {
    if (!event.end_date) return null;
    const end = new Date(event.end_date);
    return end > new Date(event.start_date) ? end : null;
}

/** Whether two moments fall on the same day for the reader. */
function sameLocalDay(a: Date, b: Date): boolean {
    return (
        a.getFullYear() === b.getFullYear() &&
        a.getMonth() === b.getMonth() &&
        a.getDate() === b.getDate()
    );
}

/** The days of an all-day event, with "All day" or the number of days. */
function formatAllDay(
    event: EventDates,
    options: Intl.DateTimeFormatOptions,
): string {
    const format = dateFormat(allDayOptions(options));
    const start = new Date(event.start_date);
    const last = lastDay(event);
    if (!last) return m.events_allDayOn({ day: format.format(start) });
    return m.events_dayRange({
        range: format.formatRange(start, last),
        count: Math.round((last.getTime() - start.getTime()) / DAY_MS) + 1,
    });
}

/** The dates to hand the device calendar.
 *
 * An all-day event goes as whole days. Android stores them as UTC days, with
 * an end the day after the last day. iOS reads them in the device time zone,
 * so it gets the same days at local midnight, and the last day as the end. */
export function deviceCalendarDates(
    event: EventDates,
    platform: string,
): { startDate: number; endDate?: number; isAllDay?: boolean } {
    const start = new Date(event.start_date);
    if (!event.all_day) {
        return {
            startDate: start.getTime(),
            endDate: timedEnd(event)?.getTime(),
        };
    }
    const last = lastDay(event) ?? start;
    if (platform === 'ios') {
        const local = (day: Date) =>
            new Date(
                day.getUTCFullYear(),
                day.getUTCMonth(),
                day.getUTCDate(),
            ).getTime();
        return {
            startDate: local(start),
            endDate: local(last),
            isAllDay: true,
        };
    }
    return {
        startDate: start.getTime(),
        endDate: last.getTime() + DAY_MS,
        isAllDay: true,
    };
}

/** The values of a form's two date fields: `datetime-local` values for a timed
 *  event, `date` values for an all-day one. An empty end has no end. */
export interface DateInputs {
    start: string;
    end: string;
}

/** The time a timed event starts at when it was all-day from the start. */
export const DEFAULT_START_TIME = '20:00';

/** A day value moved by a number of days. */
function addDays(day: string, days: number): string {
    const date = new Date(`${day}T00:00:00Z`);
    date.setUTCDate(date.getUTCDate() + days);
    return date.toISOString().slice(0, 10);
}

/** The number of days from one day value to another. */
function daysBetween(from: string, to: string): number {
    return Math.round(
        (new Date(`${to}T00:00:00Z`).getTime() -
            new Date(`${from}T00:00:00Z`).getTime()) /
            DAY_MS,
    );
}

/** The day fields for timed ones: the same days, and no last day when it is
 *  the first one or before it. */
export function toDayInputs(times: DateInputs): DateInputs {
    const start = times.start.slice(0, 10);
    const end = times.end.slice(0, 10);
    return { start, end: end > start ? end : '' };
}

/** The timed fields for day ones. The times the event had before come back,
 *  on the new days; without them it starts at 20:00, with no end. */
export function toTimeInputs(
    days: DateInputs,
    before: DateInputs | null,
): DateInputs {
    if (!days.start) return { start: '', end: '' };
    const startTime = before?.start.slice(11) || DEFAULT_START_TIME;
    const start = `${days.start}T${startTime}`;
    if (!before?.end) return { start, end: '' };
    // An evening that ended after midnight still ends the day after.
    const endDay =
        days.end ||
        addDays(
            days.start,
            daysBetween(before.start.slice(0, 10), before.end.slice(0, 10)),
        );
    return { start, end: `${endDay}T${before.end.slice(11)}` };
}

/** The value of a date and time field for a moment, in the device time zone. */
function timeInput(d: Date): string {
    const pad = (n: number) => n.toString().padStart(2, '0');
    return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

/** A date and time field's value read as a wall clock, in milliseconds: the
 *  sums on it skip the changes of time zone offset. */
function wallClock(input: string): number {
    return Date.parse(`${input}Z`);
}

/** The value of a date and time field for a wall clock in milliseconds. */
function wallClockInput(ms: number): string {
    const d = new Date(ms);
    const pad = (n: number) => n.toString().padStart(2, '0');
    // A year typed digit by digit goes through 0002, 0020…: it keeps 4 digits.
    const year = d.getUTCFullYear().toString().padStart(4, '0');
    return `${year}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}T${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}`;
}

/** The end field of a timed event after its start moved from `before` to
 *  `after`: the event keeps its length on the clock, across a change of
 *  summer time too. An empty end, or one that was before the old start,
 *  stays as it is. */
export function followStart(
    before: string,
    after: string,
    end: string,
): string {
    const length = wallClock(end) - wallClock(before);
    const start = wallClock(after);
    if (!(length >= 0) || Number.isNaN(start)) return end;
    return wallClockInput(start + length);
}

/** The form values of an event's dates, as the API sends them. A timed date
 *  is shown in the device time zone, an all-day one is its UTC day. */
export function dateInputs(event: EventDates): DateInputs {
    const input = (iso: string) =>
        event.all_day ? iso.slice(0, 10) : timeInput(new Date(iso));
    return {
        start: input(event.start_date),
        end: event.end_date ? input(event.end_date) : '',
    };
}

/** The end field of a new timed event after its start was picked. An empty end
 *  takes the start's value, so only the hour is left to change. A filled one
 *  moves with the start. */
export function endAfterStart(
    before: string,
    after: string,
    end: string,
): string {
    return end ? followStart(before, after, end) : after;
}

/** Whether the end field holds the start's value: the event has no end. */
export function endsAtStart(inputs: DateInputs): boolean {
    return inputs.end === inputs.start;
}

/** The dates the API takes for the form values. An all-day event sends its
 *  days at 00:00 UTC, and no last day when it is the first. A timed event
 *  that ends as it starts sends no end. */
export function datesPayload(
    inputs: DateInputs,
    allDay: boolean,
): { start_date: string; end_date: string | null } {
    if (allDay) {
        return {
            start_date: `${inputs.start}T00:00:00Z`,
            end_date:
                inputs.end > inputs.start ? `${inputs.end}T00:00:00Z` : null,
        };
    }
    return {
        start_date: new Date(inputs.start).toISOString(),
        end_date:
            inputs.end && !endsAtStart(inputs)
                ? new Date(inputs.end).toISOString()
                : null,
    };
}

/** The day at the head of a list row: the weekday and the day of the start
 *  ("Fri", "20"). An all-day event over several days of one month shows them
 *  as a range ("20–22"). Over two months it shows its first day only: the
 *  row's second line has the whole range. */
export function listDay(event: EventDates): { weekday: string; day: string } {
    const allDay = event.all_day ?? false;
    const weekday = formatEventDay(event.start_date, allDay, {
        weekday: 'short',
    });
    const day = formatEventDay(event.start_date, allDay, { day: 'numeric' });
    const last = allDay ? lastDay(event) : null;
    const start = new Date(event.start_date);
    if (
        !last ||
        last.getUTCMonth() !== start.getUTCMonth() ||
        last.getUTCFullYear() !== start.getUTCFullYear()
    ) {
        return { weekday, day };
    }
    const lastNumber = formatEventDay(last.toISOString(), true, {
        day: 'numeric',
    });
    return { weekday, day: `${day}–${lastNumber}` };
}

/** When an event takes place, beside its day in a list row: its time, "All
 *  day", or its days when it takes several. */
export function listTime(event: EventDates): string {
    if (!event.all_day) return formatTime(event.start_date);
    if (!lastDay(event)) return m.events_allDay();
    return formatEventWhen(event);
}
