import {
    type CreateQueryResult,
    createQuery,
    type DefinedCreateQueryResult,
    hashKey,
    type QueryKey,
    skipToken,
} from '@tanstack/svelte-query';
import { forgetPersisted } from '#lib/offline/persister.ts';
import { ApiError, apiQuery, queryClient } from '#lib/query.ts';
import { goto } from '$app/navigation';

/** What leaveWhenGone reads of a detail query. */
interface DetailQuery {
    readonly error: unknown;
    readonly isFetching: boolean;
}

/** Where a detail page goes when its item is gone. */
interface Exit {
    /** The list the detail was opened from. */
    href: string;
    /** False for a swipe preview, which is not the page being read. */
    enabled: boolean;
}

/** A detail as its load hands it over: the cache entry, the API path, and the
 *  body the load got, cached or fresh. A load that does not wait (startDetail)
 *  hands no body: the page shows a skeleton until the query has one. */
interface DetailSource<T> {
    queryKey: QueryKey;
    path: string;
    initial?: T;
}

/**
 * Leave a detail page whose item is gone or out of reach.
 *
 * A detail load may show a cached copy while it is refreshed in the background
 * (ensureDetail). When the refresh answers 404 or 403, the page leaves for its
 * list, as the load does when it has no copy, and the copy is forgotten so it
 * is not served again, even if the navigation is cut short: in memory and on
 * the device. Not while a
 * request is in flight: an older error must not bounce a reader whose refresh
 * may still succeed. A server fault keeps the copy on screen.
 *
 * Call it while the component initialises: it sets up an effect.
 */
export function leaveWhenGone(
    query: DetailQuery,
    target: () => Exit & { queryKey: QueryKey },
): void {
    // The item being left, so that it is left once. Forgotten once the page
    // shows another item: the page component stays when the reader opens
    // another item before the navigation ends, and may come back.
    let leftFor: string | null = null;
    $effect(() => {
        const { href, queryKey, enabled } = target();
        const err = query.error;
        const item = JSON.stringify(queryKey);
        if (leftFor !== item) leftFor = null;
        if (leftFor === item || !enabled || query.isFetching) return;
        if (!(err instanceof ApiError)) return;
        if (err.status !== 403 && err.status !== 404) return;
        leftFor = item;
        const forget = () => {
            queryClient.removeQueries({ queryKey, exact: true });
            void forgetPersisted(hashKey(queryKey));
        };
        goto(href, { replace: true }).then(forget, forget);
    });
}

/**
 * The query a detail page reads: the entry its load filled or started
 * (ensureDetail, startDetail), watched so that the refreshed copy replaces the
 * cached one on screen, and left when the item is gone (leaveWhenGone).
 * `initial` covers the swipe previews, whose data comes from a neighbour's
 * preloadData.
 *
 * Call it while the component initialises.
 */
export function createDetailQuery<T extends object>(
    source: () => DetailSource<T> & { initial: T },
    exit: () => Exit,
): DefinedCreateQueryResult<T>;
export function createDetailQuery<T extends object>(
    source: () => DetailSource<T>,
    exit: () => Exit,
): CreateQueryResult<T>;
export function createDetailQuery<T extends object>(
    source: () => DetailSource<T>,
    exit: () => Exit,
): CreateQueryResult<T> {
    const query = createQuery(() => {
        const { queryKey, path, initial } = source();
        return {
            queryKey,
            queryFn: () => apiQuery<T>(path),
            initialData: initial,
        };
    });
    leaveWhenGone(query, () => ({ ...exit(), queryKey: source().queryKey }));
    return query;
}

/**
 * A cache entry read without loading it: for a layout that shows what its
 * detail page loaded, such as the neighbours of the swipe, and must follow
 * the refreshed copy. Undefined while nothing is cached under the key.
 */
export function cachedDetail<T>(queryKey: () => QueryKey | undefined) {
    return createQuery<T>(() => ({
        queryKey: queryKey() ?? ['cached-detail-none'],
        queryFn: skipToken,
    }));
}
