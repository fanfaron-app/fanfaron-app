/**
 * The master lists of the list-detail sections: their cache key and how to
 * fetch one page.
 *
 * The list shows them, and the detail beside it reads the same entry to find
 * its neighbours. One definition keeps the two in step: a swipe moves through
 * the list the reader sees, with its filters, its order and, in the
 * aggregated view, its bands.
 */

import type { QueryKey } from '@tanstack/svelte-query';
import { get } from 'svelte/store';
import { apiFetch } from '#lib/api.ts';
import type { InfinitePage } from '#lib/components/InfiniteList.svelte';
import { EVENT_TYPES } from '#lib/eventTypes.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { savedPage } from '#lib/offline/persister.ts';
import { ApiError, qk } from '#lib/query.ts';
import { offline } from '#lib/stores/network.ts';

/** What the swipe needs of a list item. */
export interface ListItem {
    id: string;
    /** The item's band, in the aggregated lists. */
    fanfare_slug?: string;
}

/** A paged list: its cache key and how to fetch one page. */
export interface ListSource<T> {
    queryKey: QueryKey;
    queryFn: (token: string | number | null) => Promise<InfinitePage<T>>;
}

/** Fetch one page of a list that answers `{items, next_cursor}`. */
async function fetchPage<T>(url: string): Promise<InfinitePage<T>> {
    const response = await apiFetch(url);
    // An ApiError, so a refusal (4xx) is not asked again: see retryQuery.
    if (!response.ok) throw new ApiError(response.status);
    const body = await response.json();
    return { items: body.items, next: body.next_cursor ?? null };
}

/** The activity feed of a band, or of every band in the aggregated scope. */
export function activityListSource<T = ListItem>(scope: string): ListSource<T> {
    const endpoint =
        scope === ALL_SCOPE
            ? '/api/auth/activity'
            : `/api/fanfare/${scope}/activity`;
    return {
        queryKey: qk.activity(endpoint),
        queryFn(token) {
            let url = `${endpoint}?limit=20`;
            if (token) url += `&cursor=${encodeURIComponent(String(token))}`;
            return fetchPage<T>(url);
        },
    };
}

/** The announcements of a band, or of every band in the aggregated scope. */
export function announcementListSource<T = ListItem>(
    scope: string,
): ListSource<T> {
    return {
        queryKey: qk.announcements(scope),
        async queryFn(token) {
            // The aggregated endpoint returns them all at once, as an array.
            if (scope === ALL_SCOPE) {
                const response = await apiFetch('/api/auth/announcements');
                if (!response.ok) throw new ApiError(response.status);
                return { items: await response.json(), next: null };
            }
            let url = `/api/fanfare/${scope}/announcements?limit=20`;
            if (token) url += `&cursor=${encodeURIComponent(String(token))}`;
            return fetchPage<T>(url);
        },
    };
}

/** The events of a page of the agenda. */
export const EVENT_PAGE = 20;

/** The events over loaded with the first page: enough to fill the space
 *  above today, few enough that the keyboard reaches today soon. */
export const FIRST_ENDED_PAGE = 3;

/** The filters of the event list. The agenda shows the events over above
 *  today and the others below, each side its own list. */
export interface EventListFilters {
    filter: 'upcoming' | 'ended';
    statuses: string[];
    typeIds: string[];
    /** An event the first page reaches, when the list opens on it. */
    through?: string | null;
}

/** The events of a band, or of every band, with the list's filters. */
export function eventListSource<T = ListItem>(
    scope: string,
    filters: EventListFilters,
): ListSource<T> {
    const { filter, statuses, typeIds, through } = filters;
    return {
        // Arrays go into the key as they are: TanStack hashes keys
        // structurally. A list that reaches an event has its own entry, so
        // the agenda that opens on today keeps its short first page.
        queryKey: qk.events(scope, {
            filter,
            statuses,
            typeIds,
            ...(through ? { through } : {}),
        }),
        async queryFn(token) {
            const base =
                scope === ALL_SCOPE
                    ? '/api/auth/events'
                    : `/api/fanfare/${scope}/events`;
            const limit =
                filter === 'ended' && !token ? FIRST_ENDED_PAGE : EVENT_PAGE;
            let url = `${base}?filter=${filter}&limit=${limit}`;
            url += `&status=${statuses.join(',')}`;
            // Every type picked is no type filter.
            if (typeIds.length > 0 && typeIds.length < EVENT_TYPES.length) {
                url += `&event_type=${typeIds.join(',')}`;
            }
            if (token) url += `&cursor=${encodeURIComponent(String(token))}`;
            if (through && !token) {
                try {
                    return await fetchPage<T>(
                        `${url}&through=${encodeURIComponent(through)}`,
                    );
                } catch (error) {
                    // Offline, the cache only has the pages the agenda
                    // loads when it opens on today.
                    if (!get(offline)) throw error;
                }
            }
            return fetchPage<T>(url);
        },
    };
}

/** The filters of the claim list. The aggregated list filters on the status
 *  only. */
export interface ExpenseListFilters {
    status: string;
    eventId: string | null;
    musicianId: string | null;
}

/** The claim list's filters, read from the address: the list's own, or the
 *  claim's beside it, which carries them. */
export function expenseListFilters(url: {
    readonly searchParams: { get(name: string): string | null };
}): ExpenseListFilters {
    return {
        status: url.searchParams.get('status') ?? '',
        eventId: url.searchParams.get('event_id'),
        musicianId: url.searchParams.get('musician_id'),
    };
}

/** The claims of a band, or of every band, with the list's filters. */
export function expenseListSource<T = ListItem>(
    scope: string,
    filters: ExpenseListFilters,
): ListSource<T> {
    const aggregated = scope === ALL_SCOPE;
    const { status, eventId, musicianId } = filters;
    return {
        queryKey: aggregated
            ? qk.expenses(scope, { status })
            : qk.expenses(scope, { status, eventId, musicianId }),
        queryFn(token) {
            const params = new URLSearchParams();
            if (status) params.set('status', status);
            if (!aggregated) {
                if (eventId) params.set('event_id', eventId);
                if (musicianId) params.set('musician_id', musicianId);
            }
            params.set('limit', '20');
            if (token) params.set('cursor', String(token));
            return fetchPage<T>(
                aggregated
                    ? `/api/auth/expenses?${params}`
                    : `/api/fanfare/${scope}/expenses?${params}`,
            );
        },
    };
}

/** How the board reads the claims: by musician, or by event. */
export type ExpenseDirectory = 'by-musician' | 'by-event';

/** A directory of the claims of a band, or of every band. Its pages go by
 *  offset. The directory by event has a row for the claims with no event. */
export function expenseDirectorySource<T = ListItem>(
    scope: string,
    view: ExpenseDirectory,
): ListSource<T> {
    const base =
        scope === ALL_SCOPE
            ? `/api/auth/expenses/${view}`
            : `/api/fanfare/${scope}/expenses/${view}`;
    return {
        queryKey: qk.expenses(scope, { view }),
        async queryFn(token) {
            const params = new URLSearchParams();
            params.set('limit', '20');
            params.set('offset', String(token ?? 0));
            if (view === 'by-event') params.set('include_no_event', 'true');
            const response = await apiFetch(`${base}?${params}`);
            if (!response.ok) throw new ApiError(response.status);
            const body = await response.json();
            return { items: body.items, next: body.next_offset ?? null };
        },
    };
}

/** Which pieces a list holds: the active ones, the archived ones, or all. */
export type PieceFilter = 'active' | 'archived' | 'all';

/** Which pieces the piece list shows. The archives show only the archived
 *  pieces. Otherwise the list shows the active ones, and a search looks
 *  through the archived ones too, so that a tune nobody plays any more is
 *  never taken for deleted. */
export function pieceFilter(search: {
    query: string;
    showArchived: boolean;
}): PieceFilter {
    if (search.showArchived) return 'archived';
    return search.query ? 'all' : 'active';
}

/** The `active` parameter of the piece list for a filter, if it takes one. */
export function activeParam(filter: PieceFilter): string | null {
    return filter === 'all' ? null : String(filter === 'active');
}

/** Fetch one page of the pieces of a band, or of every band, that a filter
 *  keeps, matching a search. */
export function fetchPiecePage<T = ListItem>(
    scope: string,
    search: string,
    filter: PieceFilter,
    token: string | number | null,
): Promise<InfinitePage<T>> {
    const base =
        scope === ALL_SCOPE
            ? '/api/auth/pieces'
            : `/api/fanfare/${scope}/pieces`;
    let url = `${base}?limit=20`;
    const active = activeParam(filter);
    if (active) url += `&active=${active}`;
    if (search) url += `&search=${encodeURIComponent(search)}`;
    if (token) url += `&cursor=${encodeURIComponent(String(token))}`;
    return fetchPage<T>(url);
}

/** The pieces of a band, or of every band, that a filter keeps, matching a
 *  search. When the server cannot be reached, a next page comes from the
 *  copy of the library kept offline, if it holds it. */
export function pieceListSource<T = ListItem>(
    scope: string,
    search: string,
    filter: PieceFilter,
): ListSource<T> {
    const queryKey = qk.pieces(scope, search, filter);
    return {
        queryKey,
        async queryFn(token) {
            try {
                return await fetchPiecePage<T>(scope, search, filter, token);
            } catch (error) {
                // A refusal is the server's answer. The first page is
                // restored by the persister, which tells it is a copy.
                if (token === null || error instanceof ApiError) throw error;
                const page = await savedPage(queryKey, token);
                if (!page) throw error;
                return page as InfinitePage<T>;
            }
        },
    };
}
