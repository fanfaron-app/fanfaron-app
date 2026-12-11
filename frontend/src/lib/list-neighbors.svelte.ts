/**
 * The neighbours of a detail in the list beside it, for the swipe and the
 * arrow keys.
 *
 * They come from the list the reader sees, read from its cache entry: same
 * filters, same order and, in the aggregated view, the same bands. When the
 * detail is the last item loaded, the next page is fetched, so the swipe goes
 * on where the list would on scrolling.
 */

import { createInfiniteQuery, skipToken } from '@tanstack/svelte-query';
import type { InfinitePage } from '#lib/components/InfiniteList.svelte';
import type { ListItem, ListSource } from '#lib/list-sources.ts';
import { neighborHref } from '#lib/nav.ts';

export type { ListItem };

/** Where a detail stands in its list. */
export interface ListNeighbors<T extends ListItem> {
    /** The list holds the detail. When it does not (an item opened from a
     *  link that the filters leave out, or one past the pages loaded), the
     *  caller falls back on other neighbours. */
    readonly found: boolean;
    readonly previous: T | null;
    readonly next: T | null;
    /** The first item of the list, null while it loads or when it is empty. */
    readonly first: T | null;
}

/**
 * Follow `id` in the list `source` describes. A null source or id turns it
 * off. Call it while the component initialises.
 */
export function listNeighbors<T extends ListItem>(
    args: () => { source: ListSource<T> | null; id: string | null },
): ListNeighbors<T> {
    const query = createInfiniteQuery(() => {
        const { source, id } = args();
        // The same options as the list's own query, which reads the same
        // entry: the two share its pages.
        return {
            queryKey: source?.queryKey ?? ['list-neighbors-none'],
            queryFn:
                source && id
                    ? ({ pageParam }: { pageParam: string | number | null }) =>
                          source.queryFn(pageParam)
                    : skipToken,
            initialPageParam: null as string | number | null,
            getNextPageParam: (page: InfinitePage<T>) => page.next,
        };
    });

    const items = $derived(
        query.data?.pages.flatMap((page) => page.items) ?? [],
    );
    const index = $derived.by(() => {
        const { source, id } = args();
        if (!source || !id) return -1;
        return items.findIndex((item) => item.id === id);
    });

    // The last item loaded has its next neighbour on the next page.
    $effect(() => {
        if (index < 0 || index < items.length - 1) return;
        // Not while any page loads: a refetch of every page ends the same
        // way.
        if (!query.hasNextPage || query.isFetching) return;
        // A page that failed (offline) is not asked again in a loop: the
        // list asks again when it loads again, as on scrolling.
        if (query.isFetchNextPageError) return;
        // The list and the detail beside it share the pages: one asking
        // while the other loads must not cancel its request.
        void query.fetchNextPage({ cancelRefetch: false });
    });

    return {
        get found() {
            return index >= 0;
        },
        get previous() {
            return index > 0 ? items[index - 1] : null;
        },
        get next() {
            return index >= 0 ? (items[index + 1] ?? null) : null;
        },
        get first() {
            return items[0] ?? null;
        },
    };
}

/** Where `id` stands in a list already at hand, such as a page's own list of
 *  items. */
export function neighborsIn<T extends ListItem>(
    items: T[] | undefined,
    id: string | null,
): ListNeighbors<T> {
    const index = items && id ? items.findIndex((item) => item.id === id) : -1;
    return {
        found: index >= 0,
        previous: index > 0 && items ? items[index - 1] : null,
        next: index >= 0 && items ? (items[index + 1] ?? null) : null,
        first: items?.[0] ?? null,
    };
}

/**
 * The neighbour to swipe to: the list's when it holds the detail, else the
 * fallback's, the neighbours the detail's own load gave. That is the case
 * while the list loads, and for an item it does not hold, such as one opened
 * from a link that its filters leave out.
 */
export function neighborOrFallback<T extends ListItem>(
    fromList: ListNeighbors<T>,
    side: 'previous' | 'next',
    fallback: string | null,
): ListItem | null {
    if (fromList.found) return fromList[side];
    return fallback ? { id: fallback } : null;
}

/** The address of a neighbour, in its own band: in the aggregated view, the
 *  next item of the list can belong to another band than the one shown. */
export function neighborItemHref(
    section: string,
    item: ListItem | null,
    opts: { isAll: boolean; slug: string; params?: URLSearchParams },
): string | null {
    if (!item) return null;
    return neighborHref(section, item.id, {
        ...opts,
        slug: item.fanfare_slug ?? opts.slug,
    });
}
