// A group ties events together: a festival, a weekend, a tour. The agenda
// shows its events as one block, at the place of the first one. An event of
// another band, or of no group, that falls between them shows after the block.

import type { AgendaEntry, AgendaMonth } from '#lib/agenda.svelte.ts';
import { isOver } from '#lib/eventDates.ts';

/** A group, as an event refers to it. */
export interface GroupRef {
    id: string;
    name: string;
}

/** What gathering needs of an event. */
export interface GroupedEvent {
    id: string;
    start_date: string;
    end_date: string | null;
    all_day: boolean;
    ends_at?: string;
    confirmation_status: string;
    my_status: string | null;
    group?: GroupRef | null;
    deleted_at?: string | null;
    is_draft?: boolean;
}

/** The events of one group in one month, in the order of the list. */
export interface GroupBlock<T> {
    kind: 'group';
    key: string;
    group: GroupRef;
    /** Its events in this month. */
    events: T[];
    /** Every event of the group the list shows, in every month, except the
     *  deleted ones: the ring and the answers in words take them all. */
    all: T[];
    /** A month after the group's first: its heading says "continued". */
    continued: boolean;
}

/** A month of the agenda, its groups gathered. */
export interface GatheredMonth<T> {
    key: string;
    label: string;
    entries: (AgendaEntry<T> | GroupBlock<T>)[];
}

/** Gather the events of each group into one block per month, at the place of
 *  its first event in that month: each day then reads in its month. A block
 *  never crosses the Today mark: in the table, a group going on shows its
 *  events over above it. A group that shows a single event stays a plain
 *  event. A deleted event shows among its group's others, but does not count
 *  in it. A month left empty goes. */
export function gatherGroups<
    T extends {
        id: string;
        group?: GroupRef | null;
        deleted_at?: string | null;
    },
>(months: AgendaMonth<T>[]): GatheredMonth<T>[] {
    const shown = new Map<string, T[]>();
    for (const month of months) {
        for (const entry of month.entries) {
            if (entry.kind !== 'event') continue;
            const { group, deleted_at } = entry.event;
            const id = deleted_at ? null : group?.id;
            if (id) shown.set(id, [...(shown.get(id) ?? []), entry.event]);
        }
    }
    const blocks = new Map<string, GroupBlock<T>>();
    const started = new Set<string>();
    // Each side of the Today mark gathers on its own.
    let side = 0;
    const gathered: GatheredMonth<T>[] = [];
    for (const month of months) {
        const entries: GatheredMonth<T>['entries'] = [];
        for (const entry of month.entries) {
            if (entry.kind === 'today') side++;
            const group = entry.kind === 'event' ? entry.event.group : null;
            const all = group ? (shown.get(group.id) ?? []) : [];
            if (entry.kind !== 'event' || !group || all.length < 2) {
                entries.push(entry);
                continue;
            }
            const key = `group-${group.id}-${month.key}-${side}`;
            const block = blocks.get(key);
            if (block) {
                block.events.push(entry.event);
                continue;
            }
            const created: GroupBlock<T> = {
                kind: 'group',
                key,
                group,
                events: [entry.event],
                all,
                continued: started.has(group.id),
            };
            started.add(group.id);
            blocks.set(key, created);
            entries.push(created);
        }
        if (entries.length > 0) gathered.push({ ...month, entries });
    }
    return gathered;
}

/** The events of a group still waiting for my answer: not over, not
 *  cancelled, no drafts, and unanswered. */
export function awaitingMyAnswer<T extends GroupedEvent>(
    events: T[],
    now = new Date(),
): T[] {
    return events.filter(
        (event) =>
            event.confirmation_status !== 'CANCELLED' &&
            !event.is_draft &&
            !isOver(event, now) &&
            (!event.my_status || event.my_status === 'NOT_ANSWERED'),
    );
}

/** An arc of the ring of a group: my answer to one of its events, an answer
 *  still to give, or none that can be given any more. */
export type RingArc = 'PRESENT' | 'MAYBE' | 'ABSENT' | 'ask' | 'empty';

/** My answers to the events of a group, one arc per event. */
export function ringArcs<T extends GroupedEvent>(
    events: T[],
    now = new Date(),
): RingArc[] {
    const waiting = new Set(awaitingMyAnswer(events, now));
    return events.map((event) => {
        const status = event.my_status;
        if (status === 'PRESENT' || status === 'MAYBE' || status === 'ABSENT') {
            return status;
        }
        return waiting.has(event) ? 'ask' : 'empty';
    });
}

/** How many events of a group I answered each way, and how many wait for an
 *  answer. */
export function answerCounts(arcs: RingArc[]): Record<RingArc, number> {
    const counts: Record<RingArc, number> = {
        PRESENT: 0,
        MAYBE: 0,
        ABSENT: 0,
        ask: 0,
        empty: 0,
    };
    for (const arc of arcs) counts[arc]++;
    return counts;
}
