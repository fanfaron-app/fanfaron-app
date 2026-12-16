import {
    type FetchInfiniteQueryOptions,
    type InfiniteData,
    onlineManager,
    type QueryKey,
} from '@tanstack/svelte-query';
import type { InfinitePage } from '#lib/components/InfiniteList.svelte';
import { queryClient } from '#lib/query.ts';

type Token = string | number | null;

/** The options of a list loaded page by page. The list, and a load function
 *  that starts it early, use the same ones. */
export function listQueryOptions<T>(
    queryKey: QueryKey,
    queryFn: (token: Token) => Promise<InfinitePage<T>>,
) {
    return {
        queryKey,
        queryFn: ({ pageParam }: { pageParam: Token }) => queryFn(pageParam),
        initialPageParam: null as Token,
        getNextPageParam: (page: InfinitePage<T>) => page.next,
    };
}

/** While the rows of new filters load, the rows shown stay, minus those the
 *  new filters leave out: a tick taken off shows at once. Only from the same
 *  list, as `sameList` tells from the key: another band's rows are no preview.
 *  Nothing left is no preview either: "no events" would show, then rows.
 *  Offline, the new rows cannot load: no preview, which would wait for them. */
export function narrowedRows<P, Param>(
    sameList: (key: QueryKey) => boolean,
    narrow: (page: P) => P,
    count: (page: P) => number,
) {
    return (
        previous: InfiniteData<P, Param> | undefined,
        previousQuery: { queryKey: QueryKey } | undefined,
    ): InfiniteData<P, Param> | undefined => {
        if (
            !previous ||
            !previousQuery ||
            !onlineManager.isOnline() ||
            !sameList(previousQuery.queryKey)
        )
            return undefined;
        const pages = previous.pages.map(narrow);
        if (pages.every((page) => count(page) === 0)) return undefined;
        return { ...previous, pages };
    };
}

/** Start an infinite query from a load function. The promise settles once
 *  it is loaded or has failed, and never rejects. A query already in the
 *  cache is left to the page, which refreshes it as it needs: reloading it
 *  here would fetch every page it holds. */
export function prefetchInfinite<
    TQueryFnData,
    TKey extends QueryKey,
    TPageParam,
>(
    options: FetchInfiniteQueryOptions<
        TQueryFnData,
        Error,
        TQueryFnData,
        TKey,
        TPageParam
    >,
): Promise<void> {
    if (queryClient.getQueryData(options.queryKey) !== undefined) {
        return Promise.resolve();
    }
    return queryClient.prefetchInfiniteQuery(options);
}

/** Start loading the first page of a list from a load function. */
export function prefetchList<T>(
    queryKey: QueryKey,
    queryFn: (token: Token) => Promise<InfinitePage<T>>,
): Promise<void> {
    return prefetchInfinite(listQueryOptions(queryKey, queryFn));
}

/** An item of the lists cached under `prefix`, found by its id: what a list
 *  row already knows of a detail, for its page to show while the rest loads.
 *  Undefined when no cached list holds it. Paged lists come first. A plain
 *  array, such as the setlists or every piece of a band, is the fallback.
 *  Entries of another shape under the same prefix are skipped. */
export function findListItem<T extends { id: string }>(
    prefix: QueryKey,
    id: string,
): T | undefined {
    let fromArray: T | undefined;
    for (const [, data] of queryClient.getQueriesData({ queryKey: prefix })) {
        if (Array.isArray(data)) {
            fromArray ??= (data as T[]).find((item) => item?.id === id);
            continue;
        }
        const pages = (data as Partial<InfiniteData<InfinitePage<T>>>)?.pages;
        if (!Array.isArray(pages)) continue;
        for (const page of pages) {
            const found = page?.items?.find((item) => item.id === id);
            if (found) return found;
        }
    }
    return fromArray;
}
