import { infiniteQueryOptions } from '@tanstack/svelte-query';
import { EVENT_TYPES } from '#lib/eventTypes.ts';
import { EVENT_PAGE, FIRST_ENDED_PAGE } from '#lib/list-sources.ts';
import { apiQuery, qk } from '#lib/query.ts';

/** A page of the attendance table. */
export interface MatrixData {
    current_musician_id: string;
    is_board: boolean;
    instruments: { id: string; name: string }[];
    musicians: {
        id: string;
        name: string;
        instrument_id: string | null;
        instrument_kind: string | null;
    }[];
    events: {
        id: string;
        name: string;
        start_date: string;
        all_day: boolean;
        confirmation_status: string;
        event_type: string | null;
    }[];
    attendances: Record<string, string>;
    /** The next page, null on the last one. */
    next_cursor: string | null;
}

/** What a side of the table shows. The lists are sorted: the same choice is
 *  one key, whatever the order of the ticks. */
export interface MatrixFilters {
    side: 'ended' | 'upcoming';
    statuses: string[];
    typeIds: string[];
}

/** The filters as the table's key holds them: sorted, and no type ticked
 *  meaning every type, as the API reads it. */
export function matrixShownFilters(statuses: string[], typeIds: string[]) {
    return {
        statuses: [...statuses].sort(),
        typeIds: [...(typeIds.length ? typeIds : EVENT_TYPES)].sort(),
    };
}

/** A page of a side of the table, on the API. The events over come a few
 *  first, then whole pages, as in the list. */
function matrixPath(
    slug: string,
    { side, statuses, typeIds }: MatrixFilters,
    cursor: string | null,
): string {
    const limit = side === 'ended' && !cursor ? FIRST_ENDED_PAGE : EVENT_PAGE;
    let url = `/api/fanfare/${slug}/attendance-matrix`;
    url += `?filter=${side}&limit=${limit}&status=${statuses.join(',')}`;
    if (typeIds.length > 0 && typeIds.length < EVENT_TYPES.length)
        url += `&event_type=${typeIds.join(',')}`;
    if (cursor) url += `&cursor=${encodeURIComponent(cursor)}`;
    return url;
}

/** How long a table stays fresh. It is fetched again on each visit, as the
 *  board's answers given elsewhere do not reach it. Except right after it
 *  came: the preload of the same navigation fetched it. */
const FRESH_MS = 5000;

/** A side of a band's attendance table. The key holds what the table shows,
 *  and nothing else. */
export function matrixOptions(slug: string, filters: MatrixFilters) {
    return infiniteQueryOptions({
        queryKey: qk.matrix(slug, filters),
        queryFn: ({ pageParam }) =>
            apiQuery<MatrixData>(matrixPath(slug, filters, pageParam)),
        initialPageParam: null as string | null,
        getNextPageParam: (last: MatrixData) => last.next_cursor,
        staleTime: FRESH_MS,
        refetchOnMount: true,
    });
}
