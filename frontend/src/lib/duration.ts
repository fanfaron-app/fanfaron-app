// How long a piece or a setlist lasts. A piece's duration is typed by hand in
// minutes and seconds; a setlist adds up those of its tunes.

import * as m from '#lib/paraglide/messages.js';

/** The longest duration the editor takes: 99 minutes and 59 seconds. */
export const DURATION_MAX = 99 * 60 + 59;

/** What was typed in a duration field: seconds, none, or not a duration. */
export type ParsedDuration =
    | { valid: true; seconds: number | null }
    | { valid: false };

/** Read a duration typed as minutes and seconds. The separator may be a colon,
 *  a dot or a comma, so a numeric keypad is enough; minutes alone are whole
 *  minutes. An empty field means no duration. */
export function parseDuration(text: string): ParsedDuration {
    const typed = text.trim();
    if (typed === '') return { valid: true, seconds: null };
    const match = /^(\d{1,2})(?:\s*[:.,]\s*(\d{2}))?$/.exec(typed);
    if (!match) return { valid: false };
    const minutes = Number(match[1]);
    const seconds = Number(match[2] ?? 0);
    const total = minutes * 60 + seconds;
    if (seconds >= 60 || total === 0 || total > DURATION_MAX)
        return { valid: false };
    return { valid: true, seconds: total };
}

/** A duration as minutes and seconds: "4:30". */
export function formatDuration(seconds: number): string {
    const minutes = Math.floor(seconds / 60);
    return `${minutes}:${String(seconds % 60).padStart(2, '0')}`;
}

/** How long a setlist lasts: minutes and seconds under an hour, then hours
 *  and minutes, rounded to the nearest minute. */
export function formatTotal(seconds: number): string {
    if (seconds < 3600) return formatDuration(seconds);
    const minutes = Math.round(seconds / 60);
    return m.setlists_hoursMinutes({
        hours: Math.floor(minutes / 60),
        minutes: String(minutes % 60).padStart(2, '0'),
    });
}

/** The total of a setlist, then how many tunes have no duration:
 *  "4:30 · 1 with no duration". Null when no tune has a duration. */
export function setlistLength(setlist: {
    tune_count: number;
    duration_seconds?: number;
    untimed_count?: number;
}): string | null {
    // An older server sends neither field: the setlist then says nothing.
    const untimed = setlist.untimed_count ?? setlist.tune_count;
    if (untimed >= setlist.tune_count) return null;
    const total = formatTotal(setlist.duration_seconds ?? 0);
    if (untimed === 0) return total;
    return `${total} · ${m.setlists_untimed({ count: untimed })}`;
}

/** The same text as `setlistLength`, computed from the tunes. */
export function tunesLength(
    items: { duration_seconds?: number | null }[],
): string | null {
    const timed = items.filter((item) => item.duration_seconds);
    return setlistLength({
        tune_count: items.length,
        duration_seconds: timed.reduce(
            (sum, item) => sum + (item.duration_seconds ?? 0),
            0,
        ),
        untimed_count: items.length - timed.length,
    });
}

/** A setlist's tune count, then its length when it has one:
 *  "2 tunes · 7:45". */
export function tunesLine(count: number, length: string | null): string {
    const tunes = m.setlists_tuneCount({ count });
    return length ? `${tunes} · ${length}` : tunes;
}
