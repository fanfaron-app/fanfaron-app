import type {
    FetchInfiniteQueryOptions,
    QueryKey,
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
