import { type EventDates, endsAt } from '#lib/eventDates.ts';

/** An event the feed may show at its top: one the API lists with
 *  `filter=imminent`, with the band it belongs to. */
export interface ImminentEvent {
    id: string;
    name: string | null;
    event_type: string | null;
    start_date: string;
    end_date: string | null;
    all_day: boolean;
    /** When the event is over, by the server's rule. */
    ends_at: string;
    location: string | null;
    gps_lat: number | null;
    gps_lon: number | null;
    confirmation_status: string;
    group?: { name: string } | null;
    my_status: string | null;
    fanfare_name: string;
    fanfare_slug: string;
    fanfare_logo: string | null;
}

/** The filter that asks the event lists for the imminent events. */
export const IMMINENT_FILTER = { filter: 'imminent' } as const;

/** A day as YYYY-MM-DD, in the reader's time zone. */
function localDay(date: Date): string {
    const month = String(date.getMonth() + 1).padStart(2, '0');
    const day = String(date.getDate()).padStart(2, '0');
    return `${date.getFullYear()}-${month}-${day}`;
}

/** The day after `date`, in the reader's time zone. */
function nextDay(date: Date): Date {
    return new Date(date.getFullYear(), date.getMonth(), date.getDate() + 1);
}

/** The first and last days of an all-day event. Its days are UTC days, so
 *  they are read as they are stored, without a time zone. */
function allDayRange(event: EventDates): [string, string] {
    return [
        event.start_date.slice(0, 10),
        (event.end_date ?? event.start_date).slice(0, 10),
    ];
}

/** Whether an event is going on: today is one of its days, or it has started
 *  and is not over. */
export function isOngoing(event: EventDates, now = new Date()): boolean {
    if (event.all_day) {
        const [first, last] = allDayRange(event);
        const today = localDay(now);
        return first <= today && today <= last;
    }
    return (
        new Date(event.start_date).getTime() <= now.getTime() &&
        endsAt(event).getTime() > now.getTime()
    );
}

/** Whether an event goes on today or tomorrow, or later today. */
function isSoon(event: ImminentEvent, now: Date): boolean {
    const tomorrow = nextDay(now);
    if (event.all_day) {
        const [first, last] = allDayRange(event);
        return first <= localDay(tomorrow) && last >= localDay(now);
    }
    return (
        new Date(event.ends_at).getTime() > now.getTime() &&
        new Date(event.start_date).getTime() < nextDay(tomorrow).getTime()
    );
}

/** The time a timed event really ends, to show "until …". Null when it has no
 *  end of its own: the server's guess of a day is not a time to show. */
export function shownEnd(event: ImminentEvent): string | null {
    if (event.all_day || !event.end_date) return null;
    return new Date(event.end_date) >= new Date(event.start_date)
        ? event.end_date
        : null;
}

/** The events to show at the top of the feed: going on, or starting today or
 *  tomorrow. Cancelled events and the ones I declined are left out. */
export function imminentEvents(
    events: ImminentEvent[],
    now = new Date(),
): ImminentEvent[] {
    return events.filter(
        (e) =>
            e.confirmation_status !== 'CANCELLED' &&
            e.my_status !== 'ABSENT' &&
            isSoon(e, now),
    );
}
