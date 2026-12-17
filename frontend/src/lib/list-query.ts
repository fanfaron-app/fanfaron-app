import {
    type InfiniteData,
    type InfiniteQueryExecuteOptions,
    noop,
    onlineManager,
    type QueryKey,
} from '@tanstack/svelte-query';
import type { InfinitePage } from '#lib/components/InfiniteList.svelte';
import { persistMark, saveList } from '#lib/offline/persister.ts';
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
    TData = InfiniteData<TQueryFnData, TPageParam>,
>(
    options: InfiniteQueryExecuteOptions<
        TQueryFnData,
        Error,
        TData,
        TKey,
        TPageParam
    >,
): Promise<void> {
    if (queryClient.getQueryData(options.queryKey) !== undefined) {
        return Promise.resolve();
    }
    return queryClient.infiniteQuery(options).then(noop, noop);
}

/** The most pages warmList loads: 2,000 rows of 20. */
const MAX_WARM_PAGES = 100;

/** Load every page of a list from the server and save it on the device, for
 *  the library kept offline. The list on screen is left as it is. Rejects
 *  when the server cannot be reached, or the list could not be saved. */
export async function warmList<T>(
    queryKey: QueryKey,
    fetchPage: (token: Token) => Promise<InfinitePage<T>>,
): Promise<void> {
    const since = persistMark();
    const pages: InfinitePage<T>[] = [];
    const pageParams: Token[] = [];
    let token: Token = null;
    do {
        const page = await fetchPage(token);
        pages.push(page);
        pageParams.push(token);
        token = page.next;
        // Pages of two versions of the list, mixed: they would repeat rows.
        if (token !== null && pageParams.includes(token)) {
            throw new Error('A cursor came twice');
        }
    } while (token !== null && pages.length < MAX_WARM_PAGES);
    if (!(await saveList(queryKey, { pages, pageParams }, since))) {
        throw new Error('The list was not saved');
    }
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
 *  array, such as the setlists, or a list of one page, such as the claims of
 *  one musician, is the fallback. Entries of another shape under the same
 *  prefix are skipped. `key` reads the id of a row that has no `id`, such as
 *  a directory row by event. */
export function findListItem<T>(
    prefix: QueryKey,
    id: string,
    key: (item: T) => unknown = (item) => (item as { id?: unknown }).id,
): T | undefined {
    const matches = (item: T | null | undefined) =>
        item != null && key(item) === id;
    let fallback: T | undefined;
    for (const [, data] of queryClient.getQueriesData({ queryKey: prefix })) {
        if (Array.isArray(data)) {
            fallback ??= (data as T[]).find(matches);
            continue;
        }
        const pages = (data as Partial<InfiniteData<InfinitePage<T>>>)?.pages;
        if (!Array.isArray(pages)) {
            const items = (data as { items?: unknown } | undefined)?.items;
            if (Array.isArray(items)) fallback ??= (items as T[]).find(matches);
            continue;
        }
        for (const page of pages) {
            const found = page?.items?.find(matches);
            if (found) return found;
        }
    }
    return fallback;
}
