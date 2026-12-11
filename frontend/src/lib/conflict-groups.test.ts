import { describe, expect, it } from 'vitest';
import type { AgendaEntry } from './agenda.svelte';
import {
    type ClashingEvent,
    clashBands,
    clashState,
    groupClashes,
} from './conflict-groups';

interface Event extends ClashingEvent {
    day: string;
}

/** An event on a day, in a band, clashing with the events given. */
function event(
    id: string,
    day: string,
    band: string,
    conflicts: Record<string, 'overlap' | 'same_day'> = {},
    myStatus: string | null = null,
): Event {
    return {
        id,
        day,
        fanfare_slug: band,
        my_status: myStatus,
        conflicts: Object.entries(conflicts).map(([eventId, type]) => ({
            event_id: eventId,
            type,
        })),
    };
}

/** The entries of a list holding these events. */
function entries(...events: Event[]): AgendaEntry<Event>[] {
    return events.map((e) => ({ kind: 'event', event: e }));
}

const TODAY: AgendaEntry<Event> = {
    kind: 'today',
    key: 'today',
    day: new Date('2027-05-24T12:00:00Z'),
};

/** What the list shows, in order: an id, or the ids of a group. */
function shape(list: ReturnType<typeof groupClashes<Event>>) {
    return list.map((entry) =>
        entry.kind === 'event'
            ? entry.event.id
            : entry.kind === 'clash'
              ? `${entry.type}:${entry.events.map((e) => e.id).join('+')}`
              : 'today',
    );
}

/** The day an event shows on. */
const dayOf = (e: Event) => e.day;

describe('groupClashes', () => {
    it('shows a clash once, at the place of its first event', () => {
        const a = event('a', '24', 'bc', { b: 'same_day' });
        const b = event('b', '24', 'kr', { a: 'same_day' });

        expect(shape(groupClashes(entries(a, b), dayOf))).toEqual([
            'same_day:a+b',
        ]);
    });

    it('brings the events of a clash together', () => {
        // An event of the same day between them moves after the group.
        const a = event('a', '24', 'bc', { c: 'same_day' });
        const b = event('b', '24', 'lc');
        const c = event('c', '24', 'kr', { a: 'same_day' });

        expect(shape(groupClashes(entries(a, b, c), dayOf))).toEqual([
            'same_day:a+c',
            'b',
        ]);
    });

    it('calls a group an overlap when two of its events overlap', () => {
        const a = event('a', '25', 'kr', { b: 'overlap', c: 'same_day' });
        const b = event('b', '25', 'bc', { a: 'overlap', c: 'same_day' });
        const c = event('c', '25', 'lc', { a: 'same_day', b: 'same_day' });

        expect(shape(groupClashes(entries(a, b, c), dayOf))).toEqual([
            'overlap:a+b+c',
        ]);
    });

    it('chains clashes into one group', () => {
        const a = event('a', '25', 'kr', { b: 'overlap' });
        const b = event('b', '25', 'bc', { a: 'overlap', c: 'overlap' });
        const c = event('c', '25', 'lc', { b: 'overlap' });

        expect(shape(groupClashes(entries(a, b, c), dayOf))).toEqual([
            'overlap:a+b+c',
        ]);
    });

    it('leaves a clash with an event out of the list to its row', () => {
        const a = event('a', '24', 'bc', { gone: 'overlap' });

        expect(shape(groupClashes(entries(a), dayOf))).toEqual(['a']);
    });

    it('leaves a clash with an event on another day to its rows', () => {
        // An overlap past midnight shows on two days.
        const a = event('a', '24', 'bc', { b: 'overlap' });
        const b = event('b', '25', 'kr', { a: 'overlap' });

        expect(shape(groupClashes(entries(a, b), dayOf))).toEqual(['a', 'b']);
    });

    it('never groups across the mark of today', () => {
        const a = event('a', '24', 'bc', { b: 'same_day' });
        const b = event('b', '24', 'kr', { a: 'same_day' });

        expect(
            shape(
                groupClashes(
                    [
                        { kind: 'event', event: a },
                        TODAY,
                        { kind: 'event', event: b },
                    ],
                    dayOf,
                ),
            ),
        ).toEqual(['a', 'today', 'b']);
    });

    it('keys a group after its first event', () => {
        const a = event('a', '24', 'bc', { b: 'same_day' });
        const b = event('b', '24', 'kr', { a: 'same_day' });
        const [group] = groupClashes(entries(a, b), dayOf);

        expect(group.kind === 'clash' && group.key).toBe('clash-a');
    });
});

describe('clashState', () => {
    it('is open while two events may still be played', () => {
        const events = [
            event('a', '24', 'bc', { b: 'same_day' }, 'PRESENT'),
            event('b', '24', 'kr', { a: 'same_day' }, null),
        ];

        expect(clashState(events)).toEqual({
            settled: false,
            unanswered: true,
        });
    });

    it('is open and answered when the musician comes to both', () => {
        const events = [
            event('a', '24', 'bc', { b: 'same_day' }, 'PRESENT'),
            event('b', '24', 'kr', { a: 'same_day' }, 'MAYBE'),
        ];

        expect(clashState(events)).toEqual({
            settled: false,
            unanswered: false,
        });
    });

    it('is settled with the band the musician comes to', () => {
        const events = [
            event('a', '24', 'bc', {}, 'PRESENT'),
            event('b', '24', 'kr', {}, 'ABSENT'),
        ];

        expect(clashState(events)).toEqual({
            settled: true,
            playsWith: events[0],
        });
    });

    it('is settled without a band when the last one is not a yes', () => {
        const events = [
            event('a', '24', 'bc', {}, 'MAYBE'),
            event('b', '24', 'kr', {}, 'ABSENT'),
        ];

        expect(clashState(events)).toEqual({ settled: true, playsWith: null });
    });

    it('is settled when the musician is absent from all', () => {
        const events = [
            event('a', '24', 'bc', {}, 'ABSENT'),
            event('b', '24', 'kr', {}, 'ABSENT'),
        ];

        expect(clashState(events)).toEqual({ settled: true, playsWith: null });
    });

    it('is settled when the events left are of one band', () => {
        // The server reports no clash between two events of one band: B
        // overlaps A and C, which do not clash with each other.
        const events = [
            event('a', '25', 'x', { b: 'overlap' }, 'PRESENT'),
            event('b', '25', 'y', { a: 'overlap', c: 'overlap' }, 'ABSENT'),
            event('c', '25', 'x', { b: 'overlap' }, 'PRESENT'),
        ];

        expect(clashState(events)).toEqual({
            settled: true,
            playsWith: events[0],
        });
    });
});

describe('clashBands', () => {
    it('counts the bands, not the events', () => {
        const events = [
            event('a', '24', 'bc'),
            event('b', '24', 'bc'),
            event('c', '24', 'kr'),
        ];

        expect(clashBands(events)).toBe(2);
    });
});
