import type { InfiniteData } from '@tanstack/svelte-query';
import type { InfinitePage } from '#lib/components/InfiniteList.svelte';
import { IMMINENT_FILTER, type ImminentEvent } from '#lib/imminent.ts';
import { family, queryClient } from '#lib/query.ts';

/** The part of a feed entry an answer changes. */
interface FeedEntry {
    target_type: string | null;
    target_id: string | null;
    my_status: string | null;
}

/** Whether a cached query is the list of imminent events of a scope. */
function isImminentList(queryKey: readonly unknown[]): boolean {
    const filters = queryKey[2] as { filter?: string } | null | undefined;
    return (
        queryKey[0] === 'events' && filters?.filter === IMMINENT_FILTER.filter
    );
}

/** Show the reader's new answer to an event on the whole activity page: in the
 *  imminent band and on every feed entry about the event. The lists come from
 *  the query cache, so their items are replaced, not changed in place. */
export function showAnswer(eventId: string, status: string | null): void {
    queryClient.setQueriesData<ImminentEvent[]>(
        { predicate: (query) => isImminentList(query.queryKey) },
        (old) =>
            old?.map((e) =>
                e.id === eventId ? { ...e, my_status: status } : e,
            ),
    );
    queryClient.setQueriesData<InfiniteData<InfinitePage<FeedEntry>>>(
        { queryKey: family('activity') },
        (old) =>
            old && {
                ...old,
                pages: old.pages.map((page) => ({
                    ...page,
                    items: page.items.map((entry) =>
                        entry.target_type === 'EVENT' &&
                        entry.target_id === eventId
                            ? { ...entry, my_status: status }
                            : entry,
                    ),
                })),
            },
    );
}

/** Show an answer in every cached event list: the master dot follows the
 *  detail at once, and an event going on, which is in both lists, reads the
 *  same in each. `alternateKind`, when given, is the instrument of the answer
 *  when it is not the musician's main one, null for the main one: the row
 *  shows it beside the answer. Both the event's own row and the conflict sub-rows other
 *  events show for it: answering a conflict from the detail would otherwise
 *  leave a stale dot on the master row next to the button just tapped. Items
 *  neither touches keep their identity, so the list doesn't rebuild. */
export function showAnswerInEventLists(
    eventId: string,
    status: string | null,
    alternateKind?: string | null,
): void {
    queryClient.setQueriesData<{
        pages: {
            items: {
                id: string;
                my_status: string | null;
                my_alternate_instrument_kind?: string | null;
                conflicts?: { event_id: string; my_status: string | null }[];
            }[];
        }[];
    }>({ queryKey: family('events') }, (old) => {
        // ['events'] also matches the list page's non-paginated empty probe,
        // whose payload has no pages. Reaching for them there throws inside
        // onMutate, which cancels the mutation before it ever hits the network.
        if (!old?.pages) return old;
        return {
            ...old,
            pages: old.pages.map((p) => ({
                ...p,
                items: p.items.map((it) => {
                    const ownRow = it.id === eventId;
                    const inConflicts =
                        it.conflicts?.some((c) => c.event_id === eventId) ??
                        false;
                    if (!ownRow && !inConflicts) return it;
                    return {
                        ...it,
                        my_status: ownRow ? status : it.my_status,
                        ...(ownRow && alternateKind !== undefined
                            ? { my_alternate_instrument_kind: alternateKind }
                            : {}),
                        conflicts: it.conflicts?.map((c) =>
                            c.event_id === eventId
                                ? { ...c, my_status: status }
                                : c,
                        ),
                    };
                }),
            })),
        };
    });
    // The attendance tables seen before show it too, in my own column.
    showAnswerInTables(eventId, null, status);
    // A group's page lists my answers too: it reads them again when it next
    // shows. Not at once: the group's page patches its own copy first.
    void queryClient.invalidateQueries({
        queryKey: family('eventGroup'),
        refetchType: 'none',
    });
}

/** The part of a page of an attendance table that holds the answers. */
interface AnswerTable {
    current_musician_id: string;
    events: { id: string }[];
    attendances: Record<string, string>;
}

/** A cached attendance table, one side of today, in pages. */
interface AnswerPages {
    pages: AnswerTable[];
}

/** Show an answer in every cached attendance table that holds the event, so
 *  a table seen before shows it at once. `musicianId` null means mine. No
 *  status, or NOT_ANSWERED, clears the cell. */
export function showAnswerInTables(
    eventId: string,
    musicianId: string | null,
    status: string | null,
): void {
    queryClient.setQueriesData<AnswerPages>(
        { queryKey: family('matrix') },
        (old) => {
            if (!old?.pages.some((p) => p.events.some((e) => e.id === eventId)))
                return old;
            return {
                ...old,
                pages: old.pages.map((table) => {
                    if (!table.events.some((e) => e.id === eventId))
                        return table;
                    const key = `${eventId}:${musicianId ?? table.current_musician_id}`;
                    const attendances = { ...table.attendances };
                    if (status && status !== 'NOT_ANSWERED')
                        attendances[key] = status;
                    else delete attendances[key];
                    return { ...table, attendances };
                }),
            };
        },
    );
}

/** A musician's answer to an event, from the cached attendance table that
 *  holds the event and was read or changed last. NOT_ANSWERED when there is
 *  none. */
export function answerInTables(eventId: string, musicianId: string): string {
    const holds = (table: AnswerTable) =>
        table.events.some((e) => e.id === eventId);
    const tables = queryClient
        .getQueryCache()
        .findAll({ queryKey: family('matrix') })
        .filter((query) =>
            (query.state.data as AnswerPages | undefined)?.pages.some(holds),
        )
        .sort((a, b) => b.state.dataUpdatedAt - a.state.dataUpdatedAt);
    const table = (
        tables[0]?.state.data as AnswerPages | undefined
    )?.pages.find(holds);
    return table?.attendances[`${eventId}:${musicianId}`] ?? 'NOT_ANSWERED';
}
