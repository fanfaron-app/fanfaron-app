<script lang="ts">
import { List, Plus } from '@lucide/svelte';
import { createInfiniteQuery } from '@tanstack/svelte-query';
import { agendaSides } from '#lib/agenda.svelte.ts';
import { overlaysSettled } from '#lib/close-on-back.svelte.ts';
import AttendanceMatrix, {
    matrixSkeleton,
} from '#lib/components/AttendanceMatrix.svelte';
import BandHeader from '#lib/components/BandHeader.svelte';
import EventFilters from '#lib/components/EventFilters.svelte';
import Fab from '#lib/components/Fab.svelte';
import LinearProgress from '#lib/components/LinearProgress.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import NoEvents from '#lib/components/NoEvents.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import {
    activeFilterCount,
    defaultFilters,
    filterScope,
    passesFilters,
    rememberFilters,
    startingFilters,
    writeFilters,
} from '#lib/event-filters.ts';
import { filtersAction } from '#lib/event-list-actions.ts';
import { eventTypeOptions } from '#lib/eventTypes.ts';
import { narrowedRows } from '#lib/list-query.ts';
import { revealWhenLoaded } from '#lib/load-reveal.svelte.ts';
import { mergeOrders } from '#lib/merge-order.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    type MatrixData,
    type MatrixFilters,
    matrixOptions,
    matrixShownFilters,
} from '#lib/queries/matrix.ts';
import { currentUser } from '#lib/stores/auth.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let { data } = $props();

const scope = $derived(
    filterScope($currentUser?.id ?? '', page.params.slug ?? ''),
);
// The same rule as the list: the URL's filters, else the kept ones, else the
// defaults. The table leaves out the drafts and the deleted events. Read again only when the query itself changes. Closing the filters
// sheet goes back to the entry under it, which has the same address but a new
// URL object: reading it then would bring back the filters the user just
// changed, since the address is only written after the sheet closes.
const search = $derived(page.url.search);
const choice = $derived(
    startingFilters(new URLSearchParams(search), scope, false),
);
let filterStatuses: string[] = $derived(choice.statuses);
let filterTypeIds: string[] = $derived(choice.typeIds);

let filtersOpen = $state(false);

/** Apply the filters the user picked, and keep them for the band. While the
 *  filters sheet is open, the address waits: replacing it would replace the
 *  sheet's own entry, and back would no longer close it. */
function updateFilters(newStatuses: string[], newTypeIds: string[]) {
    const next = { statuses: newStatuses, typeIds: newTypeIds };
    rememberFilters(scope, next, false);
    filterStatuses = next.statuses;
    filterTypeIds = next.typeIds;
    if (!filtersOpen) writeUrl();
}

/** Bring back the default filters. */
function resetFilters() {
    const defaults = defaultFilters(false);
    updateFilters(defaults.statuses, defaults.typeIds);
}

/** Write the filters shown into the address, once no sheet holds it. */
async function writeUrl() {
    const here = page.url.pathname;
    await overlaysSettled();
    // Left the table meanwhile: the address is another page's now.
    if (page.url.pathname !== here) return;
    const url = new URL(page.url.href);
    writeFilters(
        url.searchParams,
        { statuses: filterStatuses, typeIds: filterTypeIds },
        false,
    );
    if (url.href === page.url.href) return;
    goto(url.toString(), {
        replace: true,
        reset: false,
    });
}

// A link from an older app may ask for the past events: the table opens on
// today all the same, and the list link drops the request.
let listHref = $derived.by(() => {
    const url = new URL(page.url.href);
    url.pathname = `/fanfare/${page.params.slug}/events`;
    url.searchParams.delete('filter');
    return url.pathname + url.search;
});

// The same header actions as the list: the filters, the way back to the list,
// and a new event for the board. The first two only read, so they stay usable
// offline. The list shows on a phone too, where links usually leave the header
// for the FAB.
const title = m.fanfare_navEvents();

const pageActions: HeaderAction[] = $derived([
    filtersAction(
        activeFilterCount(filterStatuses, filterTypeIds, false),
        () => {
            filtersOpen = true;
        },
    ),
    {
        icon: List,
        label: m.events_listView(),
        href: listHref,
        primary: true,
        offlineSafe: true,
    },
    ...(data.musician.is_board
        ? [
              {
                  icon: Plus,
                  label: m.events_newEvent(),
                  href: `/fanfare/${page.params.slug}/events/new`,
              },
          ]
        : []),
]);
const shownFilters = $derived(
    matrixShownFilters(filterStatuses, filterTypeIds),
);

/** The query of a side of the table. */
function tableOptions(side: MatrixFilters['side']) {
    return matrixOptions(page.params.slug ?? '', { side, ...shownFilters });
}

/** The cache key of a side of the table. */
function tableKey(side: MatrixFilters['side']) {
    return tableOptions(side).queryKey;
}

/** The query of a side of the table, kept up to date with the filters. New
 *  filters keep the columns shown, minus those they leave out, until their
 *  own columns come. */
function sideTable(side: MatrixFilters['side']) {
    return createInfiniteQuery(() => ({
        ...tableOptions(side),
        placeholderData: narrowedRows<MatrixData, string | null>(
            (key) =>
                key[1] === page.params.slug &&
                (key[2] as { side?: string } | null)?.side === side,
            (data) => ({
                ...data,
                events: data.events.filter((event) =>
                    passesFilters(event, {
                        statuses: filterStatuses,
                        typeIds: filterTypeIds,
                    }),
                ),
            }),
            (data) => data.events.length,
        ),
    }));
}
const ended = sideTable('ended');
const upcoming = sideTable('upcoming');
/** Columns of the old filters show while those of the new ones load. */
const refreshing = $derived(
    ended.isPlaceholderData || upcoming.isPlaceholderData,
);

const pages = $derived([
    ...(ended.data?.pages ?? []),
    ...(upcoming.data?.pages ?? []),
]);

/**
 * The musicians of every page, each once. A guest shows on the pages of the
 * events they answered: one may come in with older events. Each page comes
 * in the API's order, by section then by name, and the merge keeps it.
 */
const musicians = $derived.by(() => {
    const byId = new Map(
        pages.flatMap((table) => table.musicians).map((m) => [m.id, m]),
    );
    return mergeOrders(
        pages.map((table) => table.musicians.map((m) => m.id)),
    ).flatMap((id) => byId.get(id) ?? []);
});
const instruments = $derived([
    ...new Map(
        pages.flatMap((t) => t.instruments).map((i) => [i.id, i]),
    ).values(),
]);
const attendances = $derived(
    Object.assign({}, ...pages.map((table) => table.attendances)) as Record<
        string,
        string
    >,
);
const sides = $derived(
    agendaSides(
        ended.data?.pages.flatMap((table) => table.events) ?? [],
        upcoming.data?.pages.flatMap((table) => table.events) ?? [],
    ),
);
const first = $derived(upcoming.data?.pages[0] ?? ended.data?.pages[0]);
// The table opens with the events ahead: those over follow when they come.
const loading = $derived(upcoming.isPending);
const failed = $derived(upcoming.isError && !upcoming.data);
let box = $state<HTMLDivElement>();
revealWhenLoaded(
    () => box,
    () => loading,
);
const empty = $derived(
    !loading &&
        !failed &&
        !!ended.data &&
        sides.above.length === 0 &&
        sides.below.length === 0 &&
        !ended.hasNextPage &&
        !upcoming.hasNextPage,
);

/** One side of the table, for the table: its pages and how to load more, or
 *  again when the first one failed. */
function side(query: typeof ended) {
    return {
        more: query.hasNextPage,
        loading: query.isPending || query.isFetchingNextPage,
        failed: (query.isError && !query.data) || query.isFetchNextPageError,
        load: () => void (query.data ? query.fetchNextPage() : query.refetch()),
    };
}
</script>

<svelte:head>
	<title>{title} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={title} actions={pageActions} />

<!-- From 840 the band's app bar gives way to each section's own header, as
     beside the list. A column as tall as the screen, between the app bar and
     any band banner above it and the nav bar below it (both zero where
     hidden). The headers keep their height and the table takes the rest,
     down to the bottom: the page itself never scrolls. From 840 the app bar
     is hidden and the table's own header is inside the column.
     --header-height may still hold the height of another page's header, so
     it is left out there. -->
<div class="flex h-[calc(100dvh-var(--header-height,0px)-var(--banner-height,0px)-var(--nav-bar-height,0px))] expanded:h-[calc(100dvh-var(--banner-height,0px))] flex-col">
<div class="hidden expanded:block">
	<BandHeader fanfare={data.fanfare} {title} actions={pageActions} />
</div>

<!-- Below 840, the table starts right under the app bar. The page does not
     scroll, so a gap there would take room from the rows all the time. The
     table goes down to the nav bar. It keeps the room for the FAB under its
     last row itself, where the floating Today button shares it. -->
<section class="flex min-h-0 flex-1 flex-col space-y-4 px-4 expanded:pt-4">
	<EventFilters
		edge="top"
		bind:open={filtersOpen}
		onclose={writeUrl}
		statuses={filterStatuses}
		onStatusesChange={(s) => updateFilters(s, filterTypeIds)}
		eventTypes={eventTypeOptions()}
		selectedTypeIds={filterTypeIds}
		onTypeIdsChange={(ids) => updateFilters(filterStatuses, ids)}
		onReset={resetFilters}
	/>

	{#snippet noneAbove()}
		<NoEvents side="ended" statuses={filterStatuses} typeIds={filterTypeIds} />
	{/snippet}
	{#snippet noneBelow()}
		<NoEvents side="upcoming" statuses={filterStatuses} typeIds={filterTypeIds} onResetFilters={resetFilters} />
	{/snippet}
	<!-- Holds the table or its skeleton, so the two can cross-fade. -->
	<div bind:this={box} aria-busy={refreshing || undefined} class="relative flex min-h-0 flex-1 flex-col">
	{#if refreshing}
		<div class="absolute inset-x-0 top-0 z-30"><LinearProgress /></div>
	{/if}
	{#if loading}
		{@render matrixSkeleton()}
	{:else if failed}
		<LoadFailure retry={() => upcoming.refetch()} compact />
	{:else if empty}
		<!-- As in the list. -->
		<NoEvents side="all" statuses={filterStatuses} typeIds={filterTypeIds} onResetFilters={resetFilters} />
	{:else if first}
		<AttendanceMatrix
			fanfareSlug={data.fanfare.slug}
			currentMusicianId={first.current_musician_id}
			isBoard={first.is_board}
			{instruments}
			{musicians}
			above={sides.above}
			below={sides.below}
			older={side(ended)}
			later={side(upcoming)}
			filtersKey={JSON.stringify(shownFilters)}
			paused={refreshing}
			pageKeys={[tableKey('ended'), tableKey('upcoming')]}
			{noneAbove}
			{noneBelow}
			{attendances}
		/>
	{/if}
	</div>
	{#if !first || loading || failed || empty}
		<!-- The table keeps the FAB's room under its rows. A message keeps it
		     here, so the FAB hides none of it. -->
		<div class="h-(--fab-room-over-nav) shrink-0" aria-hidden="true"></div>
	{/if}
</section>
</div>

{#if data.musician.is_board}
	<Fab href="/fanfare/{data.fanfare.slug}/events/new" label={m.events_newEvent()} />
{/if}
