<script lang="ts" module>
export interface InfinitePage<T> {
    items: T[];
    /** Token for the next page (cursor string or offset number); null when done. */
    next: string | number | null;
}
</script>

<script lang="ts" generics="T">
import { createInfiniteQuery, type QueryKey } from '@tanstack/svelte-query';
import type { Snippet } from 'svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import { listQueryOptions } from '#lib/list-query.ts';
import { revealWhenLoaded } from '#lib/load-reveal.svelte.ts';

interface Props {
    /** TanStack query key. Encode the scope and any filters here: changing it
     *  starts a fresh query (skeleton, cold reload). A mutation invalidating the
     *  same key refetches in place, keeping the current items on screen (warm). */
    queryKey: QueryKey;
    /** Fetch one page. Receives the next-page token (null for the first page);
     *  returns the page. Must throw on failure so the query surfaces the error. */
    queryFn: (token: string | number | null) => Promise<InfinitePage<T>>;
    /** Rendered with the accumulated items (grouping/highlight live here). */
    list: Snippet<[T[]]>;
    /** Shown when the first load returns nothing. */
    empty?: Snippet;
    /** Loading placeholder; the arg is true on the very first load. */
    skeleton?: Snippet<[boolean]>;
    /** Fires after each page loads (arg true on the first) — e.g. scroll-into-view. */
    onLoaded?: (firstLoad: boolean) => void;
    /** Bound: true once every page has loaded, so a list can follow this one. */
    complete?: boolean;
    /** Bound: how many items have loaded so far. */
    count?: number;
    class?: string;
}

let {
    queryKey,
    queryFn,
    list,
    empty,
    skeleton,
    onLoaded,
    complete = $bindable(false),
    count = $bindable(0),
    class: klass = 'space-y-1',
}: Props = $props();

const query = createInfiniteQuery(() => listQueryOptions(queryKey, queryFn));

const items = $derived(query.data?.pages.flatMap((p) => p.items) ?? []);

let box = $state<HTMLDivElement>();
revealWhenLoaded(
    () => box,
    () => query.isPending,
);

$effect(() => {
    // Data on screen, not isSuccess: a failed background refetch keeps the
    // pages, and what follows them must stay.
    complete = query.data !== undefined && !query.hasNextPage;
    count = items.length;
});

// The sentinel sits at the bottom of the list; while it is on screen and more
// pages exist, keep loading. Re-arming through a $state flag (rather than the
// observer callback alone) covers the case where a freshly loaded page does not
// push the sentinel out of view, so it must trigger the next page immediately.
let sentinel = $state<HTMLDivElement>();
let sentinelVisible = $state(false);

$effect(() => {
    const el = sentinel;
    if (!el) return;
    const io = new IntersectionObserver(
        (entries) => {
            sentinelVisible = entries[0].isIntersecting;
        },
        { rootMargin: '200px' },
    );
    io.observe(el);
    return () => io.disconnect();
});

$effect(() => {
    // Not while any page loads: a refetch of every page ends the same way.
    if (sentinelVisible && query.hasNextPage && !query.isFetching) {
        // The detail beside the list shares the pages: one asking while the
        // other loads must not cancel its request.
        query.fetchNextPage({ cancelRefetch: false });
    }
});

// Notify once per settled page (first page included), for scroll-into-view.
let prevPages = 0;
$effect(() => {
    const pages = query.data?.pages.length ?? 0;
    if (pages > prevPages && !query.isFetching) {
        const first = prevPages === 0;
        prevPages = pages;
        onLoaded?.(first);
    } else if (pages < prevPages) {
        prevPages = pages;
    }
});
</script>

<div bind:this={box} class={klass}>
	{#if query.isPending}
		{@render skeleton?.(true)}
	{:else if query.isError && items.length === 0}
		<LoadFailure retry={() => query.refetch()} compact />
	{:else}
		{@render list(items)}
		{#if items.length === 0}
			{@render empty?.()}
		{/if}
		{#if query.hasNextPage}
			<div bind:this={sentinel} aria-hidden="true"></div>
		{/if}
		<!-- A page that failed under items already on screen: the same line, at
		     the bottom, retrying the page rather than the whole list. -->
		{#if query.isError && items.length > 0}
			<LoadFailure retry={() => query.fetchNextPage()} compact />
		{/if}
	{/if}
</div>
