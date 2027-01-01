import { getLocale } from '#lib/paraglide/runtime.js';

/** The locale that dates, numbers and lists are written in.
 *
 * The language is always the app's, so a date never switches language inside a
 * translated page. The region comes from the browser when the browser uses
 * that language: "en-GB" keeps its 24-hour clock in English. */
export function displayLocale(): string {
    const language = getLocale();
    const preferred =
        typeof navigator === 'undefined' ? [] : (navigator.languages ?? []);
    return (
        preferred.find((tag) => tag.split('-')[0].toLowerCase() === language) ??
        language
    );
}

const formats = new Map<string, unknown>();

/** The formatter of this kind for the display locale and these options, made
 *  once. Making one costs about 30 times what a format call does.
 *
 *  A date formatter keeps the device's time zone of when it was made. So a
 *  device moved to another zone gets new formatters without a reload, the key
 *  holds the UTC offsets of today, of January and of July. Two zones at the
 *  same offset today, such as Paris and Lagos in winter, differ in summer. */
function cached<T>(
    kind: string,
    options: object,
    create: (locale: string) => T,
): T {
    const locale = displayLocale();
    const now = new Date();
    const year = now.getFullYear();
    const offsets = [now, new Date(year, 0, 1), new Date(year, 6, 1)]
        .map((date) => date.getTimezoneOffset())
        .join(' ');
    const key = `${kind} ${locale} ${offsets} ${JSON.stringify(options)}`;
    let format = formats.get(key) as T | undefined;
    if (!format) {
        format = create(locale);
        formats.set(key, format);
    }
    return format;
}

/** A date formatter for the display locale. */
export function dateFormat(
    options: Intl.DateTimeFormatOptions,
): Intl.DateTimeFormat {
    return cached(
        'date',
        options,
        (locale) => new Intl.DateTimeFormat(locale, options),
    );
}

/** Write a date, or "Invalid Date" as `toLocaleString` does, where `format`
 *  would throw. */
function writeDate(date: Date, options: Intl.DateTimeFormatOptions): string {
    if (Number.isNaN(date.getTime())) return String(date);
    return dateFormat(options).format(date);
}

/** A number formatter for the display locale. */
function numberFormat(options: Intl.NumberFormatOptions): Intl.NumberFormat {
    return cached(
        'number',
        options,
        (locale) => new Intl.NumberFormat(locale, options),
    );
}

/** The options that write the day of an all-day event: no time, and the UTC
 *  day it is stored as, so that it is the same day for everyone. */
export function allDayOptions(
    options: Intl.DateTimeFormatOptions,
): Intl.DateTimeFormatOptions {
    const { hour: _h, minute: _m, second: _s, timeStyle: _t, ...day } = options;
    return { ...day, timeZone: 'UTC' };
}

/** Format the date of an event. The date of an all-day event is its UTC day,
 *  without a time. */
export function formatEventDay(
    iso: string,
    allDay: boolean | undefined,
    options: Intl.DateTimeFormatOptions,
): string {
    return writeDate(new Date(iso), allDay ? allDayOptions(options) : options);
}

/** A span of days: "Fri, Feb 12 → Sat, Feb 13, 2027", or one day. The first
 *  day leaves out a year the last one says too. `options` ask for the year. */
export function formatDayRange(
    start: { iso: string; allDay: boolean | undefined },
    end: { iso: string; allDay: boolean | undefined },
    options: Intl.DateTimeFormatOptions,
): string {
    const last = formatEventDay(end.iso, end.allDay, options);
    const first = formatEventDay(start.iso, start.allDay, options);
    if (first === last) return first;
    const year = (bound: typeof start) =>
        formatEventDay(bound.iso, bound.allDay, { year: 'numeric' });
    const { year: _year, ...withoutYear } = options;
    const shortFirst =
        year(start) === year(end)
            ? formatEventDay(start.iso, start.allDay, withoutYear)
            : first;
    return `${shortFirst} → ${last}`;
}

/** Format an ISO date string as a compact date+time (e.g. "Mon, Feb 19, 10:30 AM").
 *  The date of an all-day event has no time. */
export function formatDate(iso: string, allDay = false): string {
    const options: Intl.DateTimeFormatOptions = {
        weekday: 'short',
        month: 'short',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
    };
    return formatEventDay(iso, allDay, options);
}

/** Format an ISO date string as a compact day (e.g. "Jul 5, 2026"). */
export function formatDay(iso: string, allDay = false): string {
    const options: Intl.DateTimeFormatOptions = {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
    };
    return formatEventDay(iso, allDay, options);
}

/** Format an ISO date string as a short day with its weekday (e.g. "Tue, Mar 9").
 *  The year shows when it is not this one. */
export function formatWeekday(iso: string, allDay = false): string {
    const date = new Date(iso);
    const year = allDay ? date.getUTCFullYear() : date.getFullYear();
    const options: Intl.DateTimeFormatOptions = {
        weekday: 'short',
        month: 'short',
        day: 'numeric',
        year: year === new Date().getFullYear() ? undefined : 'numeric',
    };
    return formatEventDay(iso, allDay, options);
}

/** Format an ISO date string as a day in words (e.g. "December 27"). The year
 *  shows when it is not this one. */
export function formatDayMonth(iso: string, allDay = false): string {
    const date = new Date(iso);
    const year = allDay ? date.getUTCFullYear() : date.getFullYear();
    return formatEventDay(iso, allDay, {
        day: 'numeric',
        month: 'long',
        year: year === new Date().getFullYear() ? undefined : 'numeric',
    });
}

/** Join names the way the reader's language does (e.g. "A, B and C").
 *
 * Intl carries the conjunction and the comma rules across locales, which a
 * hand-written `join(', ')` would get wrong in every language but one. */
export function formatList(items: string[]): string {
    const options = { style: 'long', type: 'conjunction' } as const;
    return cached(
        'list',
        options,
        (locale) => new Intl.ListFormat(locale, options),
    ).format(items);
}

/** Format the time of an ISO date (e.g. "11:00 PM", "23:00" in French). */
export function formatTime(iso: string): string {
    return writeDate(new Date(iso), { hour: '2-digit', minute: '2-digit' });
}

/** Format an ISO date with its year and time (e.g. "July 5, 2026 at 10:30 AM"):
 *  when something was posted or filed. */
export function formatDateTime(iso: string): string {
    return dateFormat({
        year: 'numeric',
        month: 'long',
        day: 'numeric',
        hour: '2-digit',
        minute: '2-digit',
    }).format(new Date(iso));
}

/** Format an ISO date in full, with the time (e.g. "Saturday, November 7, 2026 at 2:32 PM"). */
export function formatFullDateTime(iso: string): string {
    return writeDate(new Date(iso), { dateStyle: 'full', timeStyle: 'short' });
}

/** Format an ISO date as a locale-aware relative time (e.g. "2h ago", "yesterday"). */
export function formatRelative(iso: string): string {
    const diffSec = Math.round((new Date(iso).getTime() - Date.now()) / 1000);
    const options = { numeric: 'auto' } as const;
    const rtf = cached(
        'relative',
        options,
        (locale) => new Intl.RelativeTimeFormat(locale, options),
    );
    const abs = Math.abs(diffSec);
    if (abs < 60) return rtf.format(diffSec, 'second');
    if (abs < 3600) return rtf.format(Math.round(diffSec / 60), 'minute');
    if (abs < 86400) return rtf.format(Math.round(diffSec / 3600), 'hour');
    if (abs < 2592000) return rtf.format(Math.round(diffSec / 86400), 'day');
    if (abs < 31536000)
        return rtf.format(Math.round(diffSec / 2592000), 'month');
    return rtf.format(Math.round(diffSec / 31536000), 'year');
}

/** Format a byte count for display (e.g. "4.2 MB", "820 kB", "1.5 GB").
 *
 * Intl carries the unit name across locales, which the hand-written "MB"
 * suffixes this replaced did not. A value keeps one decimal below 10. The
 * unit is chosen after rounding, so a value never reads "1,024 MB". */
export function formatBytes(bytes: number): string {
    const units = ['kilobyte', 'megabyte', 'gigabyte'] as const;
    let value = bytes / 1024;
    let unit = 0;
    const decimals = (v: number) => (v < 10 ? 1 : 0);
    const rounded = (v: number) => {
        const factor = 10 ** decimals(v);
        return Math.round(v * factor) / factor;
    };
    while (rounded(value) >= 1024 && unit < units.length - 1) {
        value /= 1024;
        unit += 1;
    }
    return numberFormat({
        style: 'unit',
        unit: units[unit],
        maximumFractionDigits: decimals(value),
    }).format(value);
}

/** Format an amount in cents as euros (e.g. "24,00 €" in French). */
export function formatAmount(cents: number): string {
    return numberFormat({
        style: 'currency',
        currency: 'EUR',
    }).format(cents / 100);
}

/** Format a percentage (e.g. "50 %" in French, "50%" in English), with up to
 *  `decimals` decimals. With `fixed`, it always shows them: "50,0 %". */
export function formatPercent(
    rate: number,
    {
        decimals = 0,
        fixed = false,
    }: { decimals?: number; fixed?: boolean } = {},
): string {
    return numberFormat({
        style: 'percent',
        minimumFractionDigits: fixed ? decimals : 0,
        maximumFractionDigits: decimals,
    }).format(rate / 100);
}
