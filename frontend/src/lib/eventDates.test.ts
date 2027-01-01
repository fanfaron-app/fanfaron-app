import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    dateInputs,
    datesPayload,
    deviceCalendarDates,
    endAfterStart,
    endsAt,
    endsAtStart,
    eventShortDay,
    eventWhenLines,
    followStart,
    formatEventRange,
    formatEventSpan,
    formatEventWhen,
    isOver,
    isUnderway,
    isUpcoming,
    lastRestoreDay,
    listDay,
    listTime,
    toDayInputs,
    toTimeInputs,
} from './eventDates';

const runtime = vi.hoisted(() => ({ locale: 'fr' }));

vi.mock('#lib/paraglide/runtime.js', async (importOriginal) => ({
    ...(await importOriginal<object>()),
    getLocale: () => runtime.locale,
}));

beforeEach(() => {
    runtime.locale = 'fr';
    vi.stubGlobal('navigator', { languages: ['fr-FR'] });
    // Evening in New York is already the next day in UTC.
    vi.stubEnv('TZ', 'America/New_York');
});

afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
});

/** The text with every kind of space as a plain one: Intl puts thin spaces
 *  around the dash of a range. */
function plain(text: string): string {
    return text.replace(/\s/g, ' ');
}

const MARKET = {
    start_date: '2026-12-05T00:00:00Z',
    end_date: null,
    all_day: true,
};
const RESIDENCY = {
    start_date: '2026-12-11T00:00:00Z',
    end_date: '2026-12-13T00:00:00Z',
    all_day: true,
};

describe('formatEventWhen', () => {
    it('writes a single day with "all day", on its UTC day', () => {
        expect(formatEventWhen(MARKET)).toBe('sam. 5 déc. · Toute la journée');
    });

    it('writes a range of days with its number of days', () => {
        expect(plain(formatEventWhen(RESIDENCY))).toBe(
            'ven. 11 – dim. 13 déc. · 3 jours',
        );
    });

    it('writes a timed event with its time', () => {
        expect(formatEventWhen({ start_date: '2026-12-05T19:00:00Z' })).toMatch(
            /^sam\. 5 déc\..*\d\d:\d\d$/,
        );
    });
});

describe('eventShortDay', () => {
    const now = new Date('2026-06-01T12:00:00Z');

    it('writes the day without the year in the current year', () => {
        expect(eventShortDay(MARKET, now)).toBe('sam. 5 déc.');
    });

    it('writes the first day of an event over several days', () => {
        expect(eventShortDay(RESIDENCY, now)).toBe('ven. 11 déc.');
    });

    it('writes the day of a timed event in local time', () => {
        // 01:00 UTC is still the evening before in New York.
        expect(eventShortDay({ start_date: '2026-12-06T01:00:00Z' }, now)).toBe(
            'sam. 5 déc.',
        );
    });

    it('adds the year of another year', () => {
        expect(eventShortDay({ start_date: '2025-12-05T19:00:00Z' }, now)).toBe(
            'ven. 5 déc. 2025',
        );
    });
});

describe('formatEventSpan', () => {
    it('gives a timed event its start and its end', () => {
        const text = plain(
            formatEventSpan({
                start_date: '2026-12-05T19:00:00Z',
                end_date: '2026-12-05T22:00:00Z',
            }),
        );
        expect(text).toMatch(/^sam\. 5 déc\..*14:00.*–.*17:00$/);
    });

    it('gives a timed event without an end its start', () => {
        expect(formatEventSpan({ start_date: '2026-12-05T19:00:00Z' })).toMatch(
            /^sam\. 5 déc\..*14:00$/,
        );
    });

    it('writes an all-day event as a list row does', () => {
        expect(formatEventSpan(MARKET)).toBe('sam. 5 déc. · Toute la journée');
    });
});

describe('listDay', () => {
    it('gives the weekday and day of a timed event, in local time', () => {
        // 01:00 UTC is still the evening before in New York.
        expect(listDay({ start_date: '2026-12-05T01:00:00Z' })).toEqual({
            weekday: 'ven.',
            day: '4',
        });
    });

    it('gives an all-day event its UTC day', () => {
        expect(listDay(MARKET)).toEqual({ weekday: 'sam.', day: '5' });
    });

    it('gives the days of an event over several days of one month', () => {
        expect(listDay(RESIDENCY)).toEqual({ weekday: 'ven.', day: '11–13' });
    });

    it('gives only the first day of an event over two months', () => {
        expect(
            listDay({
                start_date: '2026-11-30T00:00:00Z',
                end_date: '2026-12-02T00:00:00Z',
                all_day: true,
            }),
        ).toEqual({ weekday: 'lun.', day: '30' });
    });
});

describe('listTime', () => {
    it('gives the time of a timed event', () => {
        expect(listTime({ start_date: '2026-12-05T19:00:00Z' })).toBe('14:00');
    });

    it('says "all day" for a single day', () => {
        expect(listTime(MARKET)).toBe('Toute la journée');
    });

    it('gives the days of an event over several days', () => {
        expect(plain(listTime(RESIDENCY))).toBe(
            'ven. 11 – dim. 13 déc. · 3 jours',
        );
    });
});

describe('formatEventRange', () => {
    it('writes a single day in full', () => {
        expect(formatEventRange(MARKET)).toBe(
            'samedi 5 décembre 2026 · Toute la journée',
        );
    });

    it('writes a range of days in full', () => {
        expect(plain(formatEventRange(RESIDENCY))).toBe(
            'vendredi 11 – dimanche 13 décembre 2026 · 3 jours',
        );
    });

    it('treats a last day equal to the first as a single day', () => {
        expect(
            formatEventRange({ ...MARKET, end_date: MARKET.start_date }),
        ).toBe('samedi 5 décembre 2026 · Toute la journée');
    });
});

describe('eventWhenLines', () => {
    it('takes an end before the start as no end', () => {
        const lines = eventWhenLines({
            start_date: '2026-12-05T20:00:00Z',
            end_date: '2026-12-05T19:00:00Z',
        });
        expect(lines.detail).not.toMatch(/–/);
        expect(lines).toEqual(
            eventWhenLines({ start_date: '2026-12-05T20:00:00Z' }),
        );
    });

    it('puts the times under the day of a timed event', () => {
        const lines = eventWhenLines({
            start_date: '2026-12-05T20:00:00Z',
            end_date: '2026-12-05T23:00:00Z',
        });
        expect(lines.day).toBe('samedi 5 décembre 2026');
        expect(plain(lines.detail ?? '')).toBe('15:00 – 18:00');
    });

    it('gives the start time alone when the event has no end', () => {
        expect(eventWhenLines({ start_date: '2026-12-05T20:00:00Z' })).toEqual({
            day: 'samedi 5 décembre 2026',
            detail: '15:00',
        });
    });

    it('keeps an event that ends at midnight on its day', () => {
        const lines = eventWhenLines({
            start_date: '2026-12-06T02:00:00Z',
            end_date: '2026-12-06T05:00:00Z',
        });
        expect(lines.day).toBe('samedi 5 décembre 2026');
        expect(plain(lines.detail ?? '')).toBe('21:00 – 00:00');
    });

    it('keeps the whole range on one line across days', () => {
        const event = {
            start_date: '2026-12-06T02:00:00Z',
            end_date: '2026-12-06T07:00:00Z',
        };
        expect(eventWhenLines(event)).toEqual({
            day: formatEventRange(event),
            detail: null,
        });
    });

    it('says "all day" under a single day', () => {
        expect(eventWhenLines(MARKET)).toEqual({
            day: 'samedi 5 décembre 2026',
            detail: 'Toute la journée',
        });
    });

    it('counts the days under a range of days', () => {
        const lines = eventWhenLines(RESIDENCY);
        expect(plain(lines.day)).toBe(
            'vendredi 11 – dimanche 13 décembre 2026',
        );
        expect(lines.detail).toBe('3 jours');
    });
});

describe('isUpcoming', () => {
    const now = new Date('2026-12-05T15:00:00Z');

    it('keeps an all-day event upcoming until its last day is over', () => {
        expect(isUpcoming(MARKET, now)).toBe(true);
        expect(
            isUpcoming(
                {
                    ...MARKET,
                    start_date: '2026-12-04T00:00:00Z',
                    end_date: '2026-12-05T00:00:00Z',
                },
                now,
            ),
        ).toBe(true);
        expect(
            isUpcoming({ ...MARKET, start_date: '2026-12-04T00:00:00Z' }, now),
        ).toBe(false);
    });

    it('drops a timed event once it has started', () => {
        expect(isUpcoming({ start_date: '2026-12-05T14:00:00Z' }, now)).toBe(
            false,
        );
        expect(isUpcoming({ start_date: '2026-12-05T16:00:00Z' }, now)).toBe(
            true,
        );
    });
});

describe('isOver', () => {
    const now = new Date('2026-12-05T15:00:00Z');

    it('ends an event as the server does', () => {
        expect(endsAt(MARKET).toISOString()).toBe('2026-12-06T00:00:00.000Z');
        expect(
            endsAt({
                start_date: '2026-12-05T14:00:00Z',
                end_date: '2026-12-05T17:00:00Z',
            }).toISOString(),
        ).toBe('2026-12-05T17:00:00.000Z');
        expect(
            endsAt({ start_date: '2026-12-05T14:00:00Z' }).toISOString(),
        ).toBe('2026-12-06T14:00:00.000Z');
        expect(
            endsAt({
                start_date: '2026-12-05T14:00:00Z',
                end_date: '2026-12-05T13:00:00Z',
            }).toISOString(),
        ).toBe('2026-12-06T14:00:00.000Z');
        expect(
            endsAt({
                start_date: '2026-12-05T14:00:00Z',
                end_date: '2026-12-05T14:00:00Z',
            }).toISOString(),
        ).toBe('2026-12-06T14:00:00.000Z');
    });

    it("takes the server's end when the event carries it", () => {
        expect(
            endsAt({
                start_date: '2026-12-05T14:00:00Z',
                ends_at: '2026-12-05T16:00:00Z',
            }).toISOString(),
        ).toBe('2026-12-05T16:00:00.000Z');
    });

    it('puts an event under way in both lists, on UTC days', () => {
        const gig = {
            start_date: '2026-12-05T14:00:00Z',
            end_date: '2026-12-05T17:00:00Z',
        };
        expect(isUnderway(gig, now)).toBe(true);
        expect(isUnderway(gig, new Date('2026-12-05T13:00:00Z'))).toBe(false);
        expect(isUnderway(gig, new Date('2026-12-05T18:00:00Z'))).toBe(false);
        // An all-day event is under way from 00:00 UTC on its first day.
        expect(isUnderway(MARKET, now)).toBe(true);
    });

    it('keeps an event that has started from being over', () => {
        const gig = {
            start_date: '2026-12-05T14:00:00Z',
            end_date: '2026-12-05T17:00:00Z',
        };
        expect(isOver(gig, now)).toBe(false);
        expect(isOver(gig, new Date('2026-12-05T18:00:00Z'))).toBe(true);
        expect(isOver(MARKET, now)).toBe(false);
        expect(
            isOver({ ...MARKET, start_date: '2026-12-04T00:00:00Z' }, now),
        ).toBe(true);
    });
});

describe('date fields', () => {
    it('turn times into days, without a last day equal to the first', () => {
        expect(
            toDayInputs({ start: '2026-12-05T20:00', end: '2026-12-05T23:00' }),
        ).toEqual({ start: '2026-12-05', end: '' });
        expect(
            toDayInputs({ start: '2026-12-11T10:00', end: '2026-12-13T18:00' }),
        ).toEqual({ start: '2026-12-11', end: '2026-12-13' });
    });

    it('put the times back on the new days', () => {
        const before = { start: '2026-12-05T22:00', end: '2026-12-06T02:00' };
        expect(toTimeInputs({ start: '2026-12-12', end: '' }, before)).toEqual({
            start: '2026-12-12T22:00',
            end: '2026-12-13T02:00',
        });
        expect(
            toTimeInputs({ start: '2026-12-12', end: '2026-12-14' }, before),
        ).toEqual({ start: '2026-12-12T22:00', end: '2026-12-14T02:00' });
    });

    it('start at 20:00 without times from before', () => {
        expect(toTimeInputs({ start: '2026-12-05', end: '' }, null)).toEqual({
            start: '2026-12-05T20:00',
            end: '',
        });
        expect(toTimeInputs({ start: '', end: '' }, null)).toEqual({
            start: '',
            end: '',
        });
        expect(
            toTimeInputs(
                { start: '2026-12-05', end: '' },
                { start: '2026-12-01T18:00', end: '' },
            ),
        ).toEqual({ start: '2026-12-05T18:00', end: '' });
    });

    it('read an all-day event as its UTC days', () => {
        expect(dateInputs(RESIDENCY)).toEqual({
            start: '2026-12-11',
            end: '2026-12-13',
        });
        expect(dateInputs(MARKET)).toEqual({ start: '2026-12-05', end: '' });
    });

    it('read a timed event in the device time zone', () => {
        expect(
            dateInputs({
                start_date: '2026-12-06T01:00:00Z',
                end_date: '2026-12-06T04:00:00Z',
            }),
        ).toEqual({ start: '2026-12-05T20:00', end: '2026-12-05T23:00' });
    });

    it('send all-day dates as UTC days', () => {
        expect(
            datesPayload({ start: '2026-12-11', end: '2026-12-13' }, true),
        ).toEqual({
            start_date: '2026-12-11T00:00:00Z',
            end_date: '2026-12-13T00:00:00Z',
        });
        expect(
            datesPayload({ start: '2026-12-11', end: '2026-12-11' }, true),
        ).toEqual({ start_date: '2026-12-11T00:00:00Z', end_date: null });
    });

    it('send timed dates from the device time zone', () => {
        expect(
            datesPayload({ start: '2026-12-05T20:00', end: '' }, false),
        ).toEqual({ start_date: '2026-12-06T01:00:00.000Z', end_date: null });
    });

    it('send no end for a timed event that ends as it starts', () => {
        const start = '2026-12-05T20:00';
        expect(endsAtStart({ start, end: start })).toBe(true);
        expect(datesPayload({ start, end: start }, false).end_date).toBeNull();
        expect(
            datesPayload({ start, end: '2026-12-05T20:30' }, false).end_date,
        ).toBe('2026-12-06T01:30:00.000Z');
    });
});

describe('deviceCalendarDates', () => {
    it('gives Android UTC days with an end after the last day', () => {
        expect(deviceCalendarDates(RESIDENCY, 'android')).toEqual({
            startDate: Date.parse('2026-12-11T00:00:00Z'),
            endDate: Date.parse('2026-12-14T00:00:00Z'),
            isAllDay: true,
        });
    });

    it('gives iOS the same days at local midnight', () => {
        expect(deviceCalendarDates(MARKET, 'ios')).toEqual({
            startDate: new Date(2026, 11, 5).getTime(),
            endDate: new Date(2026, 11, 5).getTime(),
            isAllDay: true,
        });
    });

    it('gives a timed event its times', () => {
        expect(
            deviceCalendarDates({ start_date: '2026-12-05T19:00:00Z' }, 'ios'),
        ).toEqual({
            startDate: Date.parse('2026-12-05T19:00:00Z'),
            endDate: undefined,
        });
    });
});

describe('endAfterStart', () => {
    it('fills an empty end with the start', () => {
        expect(endAfterStart('', '2026-12-05T20:00', '')).toBe(
            '2026-12-05T20:00',
        );
    });

    it('moves a filled end with the start', () => {
        expect(
            endAfterStart(
                '2026-12-05T20:00',
                '2026-12-06T20:00',
                '2026-12-05T23:00',
            ),
        ).toBe('2026-12-06T23:00');
    });
});

describe('followStart', () => {
    it('moves the end with the start, keeping the length', () => {
        expect(
            followStart(
                '2026-12-06T13:30',
                '2027-02-06T13:30',
                '2026-12-06T17:00',
            ),
        ).toBe('2027-02-06T17:00');
    });

    it('keeps an evening that ends after midnight on the next day', () => {
        expect(
            followStart(
                '2026-12-05T22:00',
                '2026-12-12T23:00',
                '2026-12-06T01:00',
            ),
        ).toBe('2026-12-13T02:00');
    });

    it('keeps four digits to a year being typed', () => {
        expect(
            followStart(
                '2026-12-06T13:30',
                '0002-12-06T13:30',
                '2026-12-06T17:00',
            ),
        ).toBe('0002-12-06T17:00');
    });

    it('keeps the clock time across a change of summer time', () => {
        // Paris goes to summer time on 2027-03-28: the event still ends at
        // 18:00. New York changes on 2027-03-14, outside these dates.
        vi.stubEnv('TZ', 'Europe/Paris');
        expect(
            followStart(
                '2027-03-26T18:00',
                '2027-04-02T18:00',
                '2027-03-28T18:00',
            ),
        ).toBe('2027-04-04T18:00');
    });

    it('leaves an empty end empty', () => {
        expect(followStart('2026-12-05T20:00', '2026-12-06T20:00', '')).toBe(
            '',
        );
    });

    it('moves an end at the start along with it', () => {
        expect(
            followStart(
                '2026-12-05T20:00',
                '2026-12-06T21:00',
                '2026-12-05T20:00',
            ),
        ).toBe('2026-12-06T21:00');
    });

    it('leaves an end that was before the old start', () => {
        expect(
            followStart(
                '2026-12-05T20:00',
                '2026-12-06T20:00',
                '2026-12-05T19:00',
            ),
        ).toBe('2026-12-05T19:00');
    });

    it('leaves the end while the start is empty', () => {
        expect(followStart('2026-12-05T20:00', '', '2026-12-05T23:00')).toBe(
            '2026-12-05T23:00',
        );
    });
});

describe('lastRestoreDay', () => {
    it.each(['Europe/Paris', 'Indian/Reunion', 'America/New_York'])(
        'is a week after the day in Paris, on a device in %s',
        (zone) => {
            vi.stubEnv('TZ', zone);
            // March 25, 23:30 in Paris, before a change of time.
            const lateEvening = new Date('2027-03-25T22:30:00Z');
            // The year shows when it is not this one.
            expect(lastRestoreDay(lateEvening)).toMatch(/^1 avril( 2027)?$/);
        },
    );
});
