/** The band report of the settings: its default period and its URL. */

export const REPORT_MEDIA_TYPE =
    'application/vnd.oasis.opendocument.spreadsheet';

/** A day as YYYY-MM-DD, the value a date field holds. */
function isoDay(year: number, month: number, day: number): string {
    return `${year}-${String(month).padStart(2, '0')}-${String(day).padStart(2, '0')}`;
}

/** Last calendar year, the period most bands report on at their general
 *  meeting. */
export function lastYear(now: Date): { start: string; end: string } {
    const year = now.getFullYear() - 1;
    return { start: isoDay(year, 1, 1), end: isoDay(year, 12, 31) };
}

/** The API path of the report. The reader's time zone sets where each day
 *  starts, and the language the column titles. */
export function reportPath(
    slug: string,
    options: { start: string; end: string; timeZone: string; lang: string },
): string {
    const params = new URLSearchParams({
        start: options.start,
        end: options.end,
        tz: options.timeZone,
        lang: options.lang,
    });
    return `/api/fanfare/${slug}/report?${params}`;
}

/** The name the downloaded file gets, as the server names it. */
export function reportFileName(
    slug: string,
    start: string,
    end: string,
): string {
    return `export-${slug}-${start}-${end}.ods`;
}
