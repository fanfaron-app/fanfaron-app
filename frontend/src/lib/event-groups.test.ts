import { describe, expect, it } from 'vitest';
import type { AgendaMonth } from './agenda.svelte';
import { groupClashes } from './conflict-groups';
import {
    answerCounts,
    awaitingMyAnswer,
    type GroupedEvent,
    gatherGroups,
    ringArcs,
} from './event-groups';

const NOW = new Date('2027-02-10T12:00:00Z');

interface Event extends GroupedEvent {
    fanfare_slug: string;
    conflicts: { event_id: string; type: 'overlap' | 'same_day' }[];
}

/** An event of two hours on a day of February 2027. */
function event(
    id: string,
    day: number,
    group: string | null = null,
    fields: Partial<Event> = {},
): Event {
    const start = new Date(Date.UTC(2027, 1, day, 10));
    return {
        id,
        start_date: start.toISOString(),
        end_date: new Date(start.getTime() + 7_200_000).toISOString(),
        all_day: false,
        confirmation_status: 'CONFIRMED',
        my_status: null,
        group: group ? { id: group, name: `Group ${group}` } : null,
        fanfare_slug: 'turbo',
        conflicts: [],
        ...fields,
    };
}

/** A month holding these events. */
function month(key: string, ...events: Event[]): AgendaMonth<Event> {
    return {
        key,
        label: key,
        entries: events.map((e) => ({ kind: 'event', event: e })),
    };
}

/** What a list of months shows: an event's id, or a group and its events. */
function shown(months: ReturnType<typeof gatherGroups<Event>>) {
    return months.map((m) => ({
        month: m.key,
        rows: m.entries.map((entry) =>
            entry.kind === 'group'
                ? `${entry.group.id}[${entry.events.map((e) => e.id).join(',')}]`
                : entry.kind === 'event'
                  ? entry.event.id
                  : entry.kind,
        ),
    }));
}

describe('gatherGroups', () => {
    it('shows the events of a group as one block, at its first event', () => {
        const months = [
            month(
                'feb',
                event('rennes', 16, 'tour'),
                event('rehearsal', 17),
                event('brest', 18, 'tour'),
            ),
        ];

        expect(shown(gatherGroups(months))).toEqual([
            { month: 'feb', rows: ['tour[rennes,brest]', 'rehearsal'] },
        ]);
    });

    it('shows a deleted event in its group, without counting it', () => {
        const gone = {
            ...event('brest', 18, 'tour'),
            deleted_at: '2027-02-09',
        };
        const months = [
            month(
                'feb',
                event('rennes', 16, 'tour'),
                event('vannes', 17, 'tour'),
                gone,
            ),
        ];

        const gathered = gatherGroups(months);

        expect(shown(gathered)).toEqual([
            { month: 'feb', rows: ['tour[rennes,vannes,brest]'] },
        ]);
        const [block] = gathered[0].entries;
        expect(block.kind === 'group' && block.all.map(({ id }) => id)).toEqual(
            ['rennes', 'vannes'],
        );
    });

    it('leaves a deleted event alone when its group shows no other two', () => {
        const gone = {
            ...event('brest', 18, 'tour'),
            deleted_at: '2027-02-09',
        };
        const months = [month('feb', event('rennes', 16, 'tour'), gone)];

        expect(shown(gatherGroups(months))).toEqual([
            { month: 'feb', rows: ['rennes', 'brest'] },
        ]);
    });

    it('cuts a group at a change of month, each part knowing the whole', () => {
        const months = [
            month('jan', event('parade', 30, 'carnival')),
            month('feb', event('serenade', 31, 'carnival')),
        ];

        const gathered = gatherGroups(months);

        expect(shown(gathered)).toEqual([
            { month: 'jan', rows: ['carnival[parade]'] },
            { month: 'feb', rows: ['carnival[serenade]'] },
        ]);
        const parts = gathered.flatMap((m) =>
            m.entries.filter((entry) => entry.kind === 'group'),
        );
        expect(parts.map((part) => part.continued)).toEqual([false, true]);
        expect(parts.map((part) => part.all.length)).toEqual([2, 2]);
    });

    it('shows a group with a single event as a plain event', () => {
        const months = [month('feb', event('parade', 13, 'carnival'))];

        expect(shown(gatherGroups(months))).toEqual([
            { month: 'feb', rows: ['parade'] },
        ]);
    });

    it('never gathers across the Today mark', () => {
        const months: AgendaMonth<Event>[] = [
            {
                key: 'feb',
                label: 'feb',
                entries: [
                    { kind: 'event', event: event('rennes', 9, 'tour') },
                    { kind: 'today', key: 'today', day: NOW },
                    { kind: 'event', event: event('brest', 11, 'tour') },
                ],
            },
        ];

        expect(shown(gatherGroups(months))).toEqual([
            { month: 'feb', rows: ['tour[rennes]', 'today', 'tour[brest]'] },
        ]);
    });

    it('leaves the Today mark and the other events in place', () => {
        const months: AgendaMonth<Event>[] = [
            {
                key: 'feb',
                label: 'feb',
                entries: [
                    { kind: 'today', key: 'today', day: NOW },
                    { kind: 'event', event: event('rennes', 9, 'tour') },
                    { kind: 'event', event: event('brest', 11, 'tour') },
                ],
            },
        ];

        expect(shown(gatherGroups(months))).toEqual([
            { month: 'feb', rows: ['today', 'tour[rennes,brest]'] },
        ]);
    });

    it('lets a clash with an event of the group show under each event', () => {
        const vannes = event('vannes', 17, 'tour', {
            conflicts: [{ event_id: 'ball', type: 'overlap' }],
        });
        const ball = event('ball', 17, null, {
            fanfare_slug: 'beat',
            conflicts: [{ event_id: 'vannes', type: 'overlap' }],
        });
        const [gathered] = gatherGroups([
            month('apr', event('rennes', 16, 'tour'), vannes, ball),
        ]);

        const entries = groupClashes(gathered.entries, (e) =>
            e.start_date.slice(0, 10),
        );

        expect(entries.map((entry) => entry.kind)).toEqual(['group', 'event']);
    });
});

describe('awaitingMyAnswer', () => {
    it('keeps the events to come I have not answered', () => {
        const events = [
            event('answered', 13, 'c', { my_status: 'PRESENT' }),
            event('cleared', 13, 'c', { my_status: 'NOT_ANSWERED' }),
            event('waiting', 14, 'c'),
            event('over', 1, 'c'),
            event('cancelled', 14, 'c', { confirmation_status: 'CANCELLED' }),
            event('draft', 14, 'c', { is_draft: true }),
        ];

        expect(awaitingMyAnswer(events, NOW).map((e) => e.id)).toEqual([
            'cleared',
            'waiting',
        ]);
    });
});

describe('ringArcs', () => {
    it('gives each event my answer, one to give, or none any more', () => {
        const events = [
            event('present', 13, 'c', { my_status: 'PRESENT' }),
            event('maybe', 13, 'c', { my_status: 'MAYBE' }),
            event('absent', 13, 'c', { my_status: 'ABSENT' }),
            event('waiting', 14, 'c'),
            event('over', 1, 'c'),
        ];

        const arcs = ringArcs(events, NOW);

        expect(arcs).toEqual(['PRESENT', 'MAYBE', 'ABSENT', 'ask', 'empty']);
        expect(answerCounts(arcs)).toEqual({
            PRESENT: 1,
            MAYBE: 1,
            ABSENT: 1,
            ask: 1,
            empty: 1,
        });
    });
});
