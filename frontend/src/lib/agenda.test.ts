import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    AgendaScroll,
    agendaMonths,
    agendaNeighbor,
    agendaSides,
    scrollStep,
} from '#lib/agenda.svelte.ts';
import { neighborsIn } from '#lib/list-neighbors.svelte.ts';

vi.mock('#lib/paraglide/runtime.js', async (importOriginal) => ({
    ...(await importOriginal<object>()),
    getLocale: () => 'fr',
}));

beforeEach(() => {
    vi.stubGlobal('navigator', { languages: ['fr-FR'] });
    // Evening in New York is already the next day in UTC.
    vi.stubEnv('TZ', 'America/New_York');
});

afterEach(() => {
    vi.unstubAllGlobals();
    vi.unstubAllEnvs();
});

const NOW = new Date('2026-11-23T15:00:00Z');

/** A timed event, over when `ends_at` is past. */
function event(id: string, start: string, end: string) {
    return { id, start_date: start, ends_at: end, all_day: false };
}

const lastWeek = event(
    'last-week',
    '2026-11-16T20:00:00Z',
    '2026-11-16T23:00:00Z',
);
const yesterday = event(
    'yesterday',
    '2026-11-22T20:00:00Z',
    '2026-11-22T23:00:00Z',
);
const ongoing = event(
    'ongoing',
    '2026-10-31T09:00:00Z',
    '2026-11-24T18:00:00Z',
);
const tomorrow = event(
    'tomorrow',
    '2026-11-24T20:00:00Z',
    '2026-11-24T23:00:00Z',
);
const december = event(
    'december',
    '2026-12-05T20:00:00Z',
    '2026-12-05T23:00:00Z',
);

describe('agendaSides', () => {
    it('puts the events over in time order above the others', () => {
        const { above, below } = agendaSides(
            [yesterday, lastWeek],
            [tomorrow],
            NOW,
        );
        expect(above.map((e) => e.id)).toEqual(['last-week', 'yesterday']);
        expect(below.map((e) => e.id)).toEqual(['tomorrow']);
    });

    it('shows once an event that ended between the two reads', () => {
        // Read first as not over, then as over.
        const { above, below } = agendaSides(
            [yesterday],
            [yesterday, tomorrow],
            NOW,
        );
        expect(above.map((e) => e.id)).toEqual(['yesterday']);
        expect(below.map((e) => e.id)).toEqual(['tomorrow']);
    });

    it('shows once an event a page repeats', () => {
        // A page read after an event ended starts again with the last one of
        // the page before.
        const { above } = agendaSides([yesterday, lastWeek, lastWeek], [], NOW);
        expect(above.map((e) => e.id)).toEqual(['last-week', 'yesterday']);
    });

    it('keeps below an event the clock says is not over', () => {
        const { above, below } = agendaSides([tomorrow], [tomorrow], NOW);
        expect(above).toEqual([]);
        expect(below.map((e) => e.id)).toEqual(['tomorrow']);
    });
});

describe('agendaMonths', () => {
    it('puts the Today mark between the two sides, in its month', () => {
        const months = agendaMonths([lastWeek], [tomorrow, december], NOW);
        expect(months.map((m) => m.key)).toEqual(['2026-10', '2026-11']);
        expect(
            months[0].entries.map((e) =>
                e.kind === 'today' ? 'today' : e.event.id,
            ),
        ).toEqual(['last-week', 'today', 'tomorrow']);
        expect(months[1].entries).toHaveLength(1);
    });

    it('shows an event going on under the month of today', () => {
        // It started in October, and stays below the mark.
        const months = agendaMonths([lastWeek], [ongoing, tomorrow], NOW);
        expect(months).toHaveLength(1);
        expect(
            months[0].entries.map((e) =>
                e.kind === 'today' ? 'today' : e.event.id,
            ),
        ).toEqual(['last-week', 'today', 'ongoing', 'tomorrow']);
    });

    it('puts a timed event in its local month, an all-day one in its UTC month', () => {
        // 1 January 01:00 UTC is still 31 December in New York.
        const timed = event(
            'timed',
            '2027-01-01T01:00:00Z',
            '2027-01-01T03:00:00Z',
        );
        const allDay = {
            ...event('all-day', '2027-01-01T00:00:00Z', '2027-01-02T00:00:00Z'),
            all_day: true,
        };
        const labels = (below: (typeof timed)[]) =>
            agendaMonths([], below, NOW).map((m) => m.label);
        expect(labels([timed])).toEqual(['novembre 2026', 'décembre 2026']);
        expect(labels([allDay])).toEqual(['novembre 2026', 'janvier 2027']);
    });

    it('gives a month that comes back a heading of its own', () => {
        // In New York, the all-day event is in January and the timed one,
        // later in UTC, is still on 31 December.
        const allDay = {
            ...event('all-day', '2027-01-01T00:00:00Z', '2027-01-02T00:00:00Z'),
            all_day: true,
        };
        const timed = event(
            'timed',
            '2027-01-01T01:00:00Z',
            '2027-01-01T03:00:00Z',
        );
        const later = event(
            'later',
            '2027-01-09T19:00:00Z',
            '2027-01-09T21:00:00Z',
        );
        const months = agendaMonths([], [allDay, timed, later], NOW);
        expect(months.map((m) => m.label)).toEqual([
            'novembre 2026',
            'janvier 2027',
            'décembre 2026',
            'janvier 2027',
        ]);
        expect(new Set(months.map((m) => m.key)).size).toBe(4);
    });

    it('keeps the mark alone in its month when nothing else is in it', () => {
        const months = agendaMonths([], [december], NOW);
        expect(months.map((m) => m.entries.length)).toEqual([1, 1]);
        expect(months[0].entries[0].kind).toBe('today');
    });
});

describe('agendaNeighbor', () => {
    // The events over come the latest first, as the API sends them.
    const ended = [yesterday, lastWeek];
    const upcoming = [tomorrow, december];

    /** Both neighbours of an event, from the two sides given. */
    function around(
        id: string,
        sides: { ended?: typeof ended; upcoming?: typeof upcoming },
        fallback: string | null = null,
    ) {
        const lists = [
            neighborsIn(sides.ended, id),
            neighborsIn(sides.upcoming, id),
        ] as const;
        return {
            previous:
                agendaNeighbor(...lists, 'previous', fallback)?.id ?? null,
            next: agendaNeighbor(...lists, 'next', fallback)?.id ?? null,
        };
    }

    it('goes from the first event ahead back to the latest one over', () => {
        expect(around('tomorrow', { ended, upcoming })).toEqual({
            previous: 'yesterday',
            next: 'december',
        });
    });

    it('goes forward in time from an event over, across today', () => {
        expect(around('yesterday', { ended, upcoming })).toEqual({
            previous: 'last-week',
            next: 'tomorrow',
        });
        expect(around('last-week', { ended, upcoming })).toEqual({
            previous: null,
            next: 'yesterday',
        });
    });

    it('takes the detail neighbour across today while the other side loads', () => {
        // Only the way across today falls back: the other stays the list's.
        expect(around('tomorrow', { upcoming }, 'server')).toEqual({
            previous: 'server',
            next: 'december',
        });
        expect(around('yesterday', { ended }, 'server')).toEqual({
            previous: 'last-week',
            next: 'server',
        });
    });

    it('takes the detail neighbours for an event out of the agenda', () => {
        expect(around('elsewhere', { ended, upcoming }, 'server')).toEqual({
            previous: 'server',
            next: 'server',
        });
        expect(around('elsewhere', { ended, upcoming })).toEqual({
            previous: null,
            next: null,
        });
    });
});

describe('scrollStep', () => {
    it('ignores a move under the tolerance', () => {
        const state = { direction: null, anchor: 100 } as const;
        expect(scrollStep(state, 120)).toBe(state);
    });

    it('takes a move past the tolerance as a direction', () => {
        expect(scrollStep({ direction: null, anchor: 100 }, 130)).toEqual({
            direction: 'down',
            anchor: 130,
        });
        expect(scrollStep({ direction: 'down', anchor: 100 }, 70)).toEqual({
            direction: 'up',
            anchor: 70,
        });
    });

    it('measures the whole gesture, not each frame', () => {
        let state = scrollStep({ direction: 'up', anchor: 100 }, 110);
        state = scrollStep(state, 120);
        expect(state.direction).toBe('up');
        state = scrollStep(state, 130);
        expect(state).toEqual({ direction: 'down', anchor: 130 });
    });
});

/** The observers the agenda builds: their root margins, which are still
 *  connected, a way to report the watched rows resized, and a way to make the
 *  newest observer report. */
function watchRootMargins() {
    const margins: string[] = [];
    const connected: boolean[] = [];
    const reports: ((entries: IntersectionObserverEntry[]) => void)[] = [];
    const resized: (() => void)[] = [];
    let resizing = true;
    vi.stubGlobal(
        'IntersectionObserver',
        class {
            #index: number;
            constructor(
                callback: (entries: IntersectionObserverEntry[]) => void,
                options: IntersectionObserverInit,
            ) {
                this.#index = margins.length;
                margins.push(options.rootMargin ?? '');
                connected.push(true);
                reports.push(callback);
            }
            observe() {}
            disconnect() {
                connected[this.#index] = false;
            }
        },
    );
    vi.stubGlobal(
        'ResizeObserver',
        class {
            constructor(callback: () => void) {
                resized.push(callback);
            }
            observe() {}
            disconnect() {
                resizing = false;
            }
        },
    );
    return {
        margins,
        connected,
        resizing: () => resizing,
        resize: () => {
            for (const callback of resized) callback();
        },
        report: (isIntersecting: boolean) =>
            reports.at(-1)?.([
                {
                    isIntersecting,
                    boundingClientRect: { top: 100 },
                    rootBounds: { top: 0 },
                } as unknown as IntersectionObserverEntry,
            ]),
    };
}

describe('AgendaScroll.opening', () => {
    it('leaves the stuck headings out of the watched area', () => {
        const { margins } = watchRootMargins();
        new AgendaScroll(
            () => null,
            () => 72,
        ).opening({} as HTMLElement);
        expect(margins).toEqual(['-72px 0px 0px 0px']);
    });

    it('builds a valid margin when the hidden list measures below zero', () => {
        // A hidden month heading is 0 px high, and its sticky top of
        // `calc(var(--header-height) - 1px)` reads -1 px.
        const { margins } = watchRootMargins();
        new AgendaScroll(
            () => null,
            () => -1,
        ).opening({} as HTMLElement);
        expect(margins).toEqual(['0px 0px 0px 0px']);
    });

    it('builds a valid margin when the measure is not a number', () => {
        const { margins } = watchRootMargins();
        new AgendaScroll(
            () => null,
            () => Number.NaN,
        ).opening({} as HTMLElement);
        expect(margins).toEqual(['0px 0px 0px 0px']);
    });

    it('measures again when a hidden list shows', () => {
        const { margins, connected, resize } = watchRootMargins();
        let stuck = -1;
        new AgendaScroll(
            () => null,
            () => stuck,
        ).opening({} as HTMLElement);
        resize();
        stuck = 72;
        resize();
        expect(margins).toEqual(['0px 0px 0px 0px', '-72px 0px 0px 0px']);
        expect(connected).toEqual([false, true]);
    });

    it('keeps its observer for a change below half a pixel', () => {
        const { margins, resize } = watchRootMargins();
        let stuck = 72;
        new AgendaScroll(
            () => null,
            () => stuck,
        ).opening({} as HTMLElement);
        stuck = 72.3;
        resize();
        expect(margins).toEqual(['-72px 0px 0px 0px']);
    });

    it('lets a return to today finish when it measures again', () => {
        const { resize, report } = watchRootMargins();
        let stuck = 0;
        // The list's own box, scrolled to its top.
        const box = { scrollTop: 0 } as HTMLElement;
        const agenda = new AgendaScroll(
            () => box,
            () => stuck,
        );
        agenda.opening({} as HTMLElement);
        agenda.returning = true;
        stuck = 72;
        resize();
        report(true);
        expect(agenda.returning).toBe(true);
        report(true);
        expect(agenda.returning).toBe(false);
    });

    it('stops watching once detached', () => {
        const { connected, resizing } = watchRootMargins();
        const detach = new AgendaScroll(
            () => null,
            () => 72,
        ).opening({} as HTMLElement);
        detach();
        expect(connected).toEqual([false]);
        expect(resizing()).toBe(false);
    });
});
