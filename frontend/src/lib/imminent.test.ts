import { describe, expect, it } from 'vitest';
import {
    type ImminentEvent,
    imminentEvents,
    isOngoing,
    shownEnd,
} from './imminent';

// A Wednesday, mid-afternoon, in the local time zone of the test run.
const NOW = new Date(2026, 10, 18, 15, 0);

/** A local time, `days` after NOW's day. */
const at = (days: number, hours: number) =>
    new Date(2026, 10, 18 + days, hours, 0).toISOString();

/** A timed event of my band, confirmed and unanswered unless told otherwise.
 *  Without an end, the server takes it to last a day. */
function event(over: Partial<ImminentEvent>): ImminentEvent {
    const start = over.start_date ?? NOW.toISOString();
    const end = over.end_date ?? null;
    return {
        id: 'e',
        name: 'Gig',
        event_type: null,
        start_date: start,
        end_date: end,
        all_day: false,
        ends_at:
            end ??
            new Date(new Date(start).getTime() + 86_400_000).toISOString(),
        location: null,
        gps_lat: null,
        gps_lon: null,
        confirmation_status: 'CONFIRMED',
        my_status: null,
        fanfare_name: 'Band',
        fanfare_slug: 'band',
        fanfare_logo: null,
        ...over,
    };
}

/** An all-day event on UTC days, as the server stores it. */
function allDay(first: string, last: string | null = null): ImminentEvent {
    return event({
        start_date: `${first}T00:00:00+00:00`,
        end_date: last ? `${last}T00:00:00+00:00` : null,
        all_day: true,
    });
}

describe('isOngoing', () => {
    it('is ongoing between its start and its end', () => {
        const e = event({ start_date: at(0, 14), end_date: at(0, 17) });
        expect(isOngoing(e, NOW)).toBe(true);
    });

    it('is not ongoing before it starts nor after it ends', () => {
        expect(isOngoing(event({ start_date: at(0, 20) }), NOW)).toBe(false);
        const over = event({ start_date: at(0, 10), end_date: at(0, 12) });
        expect(isOngoing(over, NOW)).toBe(false);
    });

    it('reads the days of an all-day event as days', () => {
        expect(isOngoing(allDay('2026-11-18'), NOW)).toBe(true);
        expect(isOngoing(allDay('2026-11-16', '2026-11-18'), NOW)).toBe(true);
        expect(isOngoing(allDay('2026-11-19'), NOW)).toBe(false);
        expect(isOngoing(allDay('2026-11-17'), NOW)).toBe(false);
    });

    it('works out the end of an event that does not carry it', () => {
        const gig = { start_date: at(0, 14), end_date: at(0, 17) };
        expect(isOngoing(gig, NOW)).toBe(true);
        expect(
            isOngoing({ start_date: at(0, 13), end_date: at(0, 14) }, NOW),
        ).toBe(false);
        // Without an end, a gig that started an hour ago is still on.
        expect(isOngoing({ start_date: at(0, 14) }, NOW)).toBe(true);
    });
});

describe('shownEnd', () => {
    it('shows the end a timed event was given', () => {
        const e = event({ start_date: at(0, 14), end_date: at(0, 17) });
        expect(shownEnd(e)).toBe(at(0, 17));
    });

    it('shows no end without one, or with one not after the start', () => {
        expect(shownEnd(event({ start_date: at(0, 14) }))).toBeNull();
        expect(
            shownEnd(event({ start_date: at(0, 14), end_date: at(0, 12) })),
        ).toBeNull();
        expect(
            shownEnd(event({ start_date: at(0, 14), end_date: at(0, 14) })),
        ).toBeNull();
        expect(shownEnd(allDay('2026-11-18'))).toBeNull();
    });
});

describe('imminentEvents', () => {
    const names = (events: ImminentEvent[]) =>
        imminentEvents(events, NOW).map((e) => e.name);

    it('keeps the events going on, today and tomorrow', () => {
        expect(
            names([
                event({
                    name: 'Ongoing',
                    start_date: at(0, 14),
                    end_date: at(0, 17),
                }),
                event({ name: 'Tonight', start_date: at(0, 20) }),
                event({ name: 'Tomorrow night', start_date: at(1, 23) }),
                event({ name: 'In two days', start_date: at(2, 0) }),
                event({
                    name: 'Over',
                    start_date: at(0, 10),
                    end_date: at(0, 12),
                }),
            ]),
        ).toEqual(['Ongoing', 'Tonight', 'Tomorrow night']);
    });

    it('keeps the all-day events of today and tomorrow, by their days', () => {
        expect(
            names([
                { ...allDay('2026-11-18'), name: 'Today' },
                { ...allDay('2026-11-19'), name: 'Tomorrow' },
                { ...allDay('2026-11-20'), name: 'In two days' },
                { ...allDay('2026-11-17'), name: 'Yesterday' },
                { ...allDay('2026-11-15', '2026-11-18'), name: 'Last day' },
            ]),
        ).toEqual(['Today', 'Tomorrow', 'Last day']);
    });

    it('leaves out cancelled events and the ones I declined', () => {
        expect(
            names([
                event({ name: 'Cancelled', confirmation_status: 'CANCELLED' }),
                event({ name: 'Declined', my_status: 'ABSENT' }),
                event({ name: 'Maybe', my_status: 'MAYBE' }),
            ]),
        ).toEqual(['Maybe']);
    });
});
