// In the list of all the bands, the events of a clash are both in the list.
// Each one used to repeat the other in a box under it, so the clash showed
// twice. Here the events of a clash are gathered into one group, shown once.

import type { AgendaEntry } from '#lib/agenda.svelte.ts';

/** What the grouping needs of an event. */
export interface ClashingEvent {
    id: string;
    my_status: string | null;
    fanfare_slug?: string;
    conflicts: { event_id: string; type: 'overlap' | 'same_day' }[];
}

/** The events of one clash, in the order of the list. */
export interface ClashGroup<T> {
    kind: 'clash';
    key: string;
    /** `overlap` when two of them overlap, `same_day` otherwise. */
    type: 'overlap' | 'same_day';
    events: T[];
}

/** Where a clash stands. Settled once the events the musician is not absent
 *  from no longer clash with each other, as when they are all of one band.
 *  `playsWith` is an event of that band when they said they come to all. */
export type ClashState<T> =
    | { settled: false; unanswered: boolean }
    | { settled: true; playsWith: T | null };

/** Gather the events of each clash into one group, at the place of its first
 *  event. Two events go together when they clash and show on the same day;
 *  a clash with an event that is not in the list, or on another day, is left
 *  to the event's own box. A group never crosses the mark of today. Other
 *  entries, such as the blocks of a group of events, stop a run as the mark
 *  does: their events keep their own boxes. */
export function groupClashes<
    T extends ClashingEvent,
    Other extends { kind: string } = never,
>(
    entries: (AgendaEntry<T> | Other)[],
    dayOf: (event: T) => string,
): (AgendaEntry<T> | ClashGroup<T> | Other)[] {
    const result: (AgendaEntry<T> | ClashGroup<T> | Other)[] = [];
    let run: T[] = [];
    /** Group the run so far, and start a new one. */
    const flush = () => {
        result.push(...groupRun(run, dayOf));
        run = [];
    };
    for (const entry of entries) {
        if (entry.kind === 'event' && 'event' in entry) {
            run.push((entry as { kind: 'event'; event: T }).event);
        } else {
            flush();
            result.push(entry);
        }
    }
    flush();
    return result;
}

/** Group the clashes of a run of events with no mark of today in it. */
function groupRun<T extends ClashingEvent>(
    events: T[],
    dayOf: (event: T) => string,
): (AgendaEntry<T> | ClashGroup<T>)[] {
    const byId = new Map(events.map((event) => [event.id, event]));
    // Union-find: each event points towards the first event of its clash.
    const parent = new Map(events.map((event) => [event.id, event.id]));
    /** The first event of the clash `id` belongs to. */
    const root = (id: string): string => {
        let current = id;
        while (parent.get(current) !== current) {
            current = parent.get(current) as string;
        }
        return current;
    };
    const overlaps = new Set<string>();
    for (const event of events) {
        for (const conflict of event.conflicts) {
            const other = byId.get(conflict.event_id);
            if (!other || dayOf(other) !== dayOf(event)) continue;
            const [a, b] = [root(event.id), root(other.id)];
            if (a !== b) {
                // The earlier event in the list stays the root.
                const first = events.findIndex((e) => e.id === a);
                const second = events.findIndex((e) => e.id === b);
                if (first < second) parent.set(b, a);
                else parent.set(a, b);
            }
            if (conflict.type === 'overlap') overlaps.add(event.id);
        }
    }
    const groups = new Map<string, T[]>();
    for (const event of events) {
        const key = root(event.id);
        groups.set(key, [...(groups.get(key) ?? []), event]);
    }
    const result: (AgendaEntry<T> | ClashGroup<T>)[] = [];
    for (const event of events) {
        const members = groups.get(root(event.id)) ?? [event];
        if (members.length === 1) {
            result.push({ kind: 'event', event });
        } else if (members[0] === event) {
            result.push({
                kind: 'clash',
                key: `clash-${event.id}`,
                type: members.some((m) => overlaps.has(m.id))
                    ? 'overlap'
                    : 'same_day',
                events: members,
            });
        }
    }
    return result;
}

/** Where a clash stands, from the musician's answers to its events. */
export function clashState<T extends ClashingEvent>(
    events: T[],
): ClashState<T> {
    const coming = events.filter((event) => event.my_status !== 'ABSENT');
    const ids = new Set(coming.map((event) => event.id));
    const stillClash = coming.some((event) =>
        event.conflicts.some((conflict) => ids.has(conflict.event_id)),
    );
    if (!stillClash) {
        const [first] = coming;
        const allComing =
            coming.length > 0 &&
            coming.every((event) => event.my_status === 'PRESENT') &&
            clashBands(coming) === 1;
        return { settled: true, playsWith: allComing ? first : null };
    }
    return {
        settled: false,
        unanswered: events.some((event) => event.my_status === null),
    };
}

/** How many bands a clash spans. */
export function clashBands(events: ClashingEvent[]): number {
    return new Set(events.map((event) => event.fanfare_slug)).size;
}
