<script lang="ts">
import { CalendarDays, Plus, TableProperties } from '@lucide/svelte';
import type { InfiniteData, QueryKey } from '@tanstack/svelte-query';
import { type ComponentProps, tick, untrack } from 'svelte';
import { agendaNeighbor } from '#lib/agenda.svelte.ts';
import { clickedButton } from '#lib/clicked-button.ts';
import { overlaysSettled } from '#lib/close-on-back.svelte.ts';
import BandHeader from '#lib/components/BandHeader.svelte';
import CreateMenu from '#lib/components/CreateMenu.svelte';
import DetailPane from '#lib/components/DetailPane.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import EventFilters from '#lib/components/EventFilters.svelte';
import EventList from '#lib/components/EventList.svelte';
import Fab from '#lib/components/Fab.svelte';
import FanfarePicker from '#lib/components/FanfarePicker.svelte';
import type { InfinitePage } from '#lib/components/InfiniteList.svelte';
import MasterDetailHeader from '#lib/components/MasterDetailHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import ScopeHeader from '#lib/components/ScopeHeader.svelte';
import SwipeContainer from '#lib/components/SwipeContainer.svelte';
import { cachedDetail } from '#lib/detail-query.svelte.ts';
import {
    activeFilterCount,
    conflictsShown,
    defaultFilters,
    filterScope,
    rememberConflicts,
    rememberedFilters,
    rememberFilters,
    startingFilters,
    writeFilters,
} from '#lib/event-filters.ts';
import { filtersAction, setEventListActions } from '#lib/event-list-actions.ts';
import { musiciansView } from '#lib/event-musicians-view.svelte.ts';
import { eventTypeOptions } from '#lib/eventTypes.ts';
import { featureAvailable } from '#lib/features.ts';
import { listNeighbors, neighborItemHref } from '#lib/list-neighbors.svelte.ts';
import { eventListSource, type ListItem } from '#lib/list-sources.ts';
import { ALL_SCOPE, inAggregate } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { queryClient } from '#lib/query.ts';
import { currentUser, userFanfares } from '#lib/stores/auth.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { goto, preloadData } from '$app/navigation';
import { page } from '$app/state';
import EventDetailPage from './[eventId]/+page.svelte';
import EventMusiciansPage from './[eventId]/musicians/+page.svelte';

const { data, children } = $props();

const isAll = $derived(page.params.slug === ALL_SCOPE);
const showDetailAll = $derived(
    isAll && ('eventId' in page.params || 'groupId' in page.params),
);
const boardFanfares = $derived(
    $userFanfares.filter(
        (f) => inAggregate(f) && f.is_board && featureAvailable(f, 'events'),
    ),
);
// The attendance matrix is per-band; in aggregated mode we let the user pick
// which band's table to open. Viewing it isn't board-gated, so list them all.
const activeFanfares = $derived($userFanfares.filter(inAggregate));
let createMenuOpen = $state(false);
/** The button that opened the band picker of the create button. */
let createAnchor: HTMLElement | null = null;
/** Open the band picker of the create button, under the button clicked. */
function openCreate(event: MouseEvent) {
    createAnchor = clickedButton(event);
    createMenuOpen = true;
}

let matrixPickerOpen = $state(false);
/** The button that opened the band picker of the table view. */
let matrixAnchor: HTMLElement | null = null;

const isDetailRoute = $derived('eventId' in page.params);

const isNewRoute = $derived(page.url.pathname.endsWith('/events/new'));
// The page of a group of events: it fills the detail pane, beside the agenda.
const isGroupRoute = $derived('groupId' in page.params);
// A group's edit form replaces its page in the pane: it needs a way back,
// which the group's page, beside the agenda, does not.
const isGroupEditRoute = $derived(
    /\/events\/groups\/[^/]+\/edit$/.test(page.url.pathname),
);
const isMatrixRoute = $derived(page.url.pathname.endsWith('/events/matrix'));
// A page under an event, its edit form or its musician list: it fills the
// detail pane like the event.
const isEventSubpage = $derived(
    /\/events\/[^/]+\/(edit|musicians)$/.test(page.url.pathname),
);
// The musician list swipes to the next event's list, so the board can go
// through the answers event by event. The edit form does not swipe.
const isMusiciansRoute = $derived(
    /\/events\/[^/]+\/musicians$/.test(page.url.pathname),
);
const swipes = $derived(isDetailRoute && (!isEventSubpage || isMusiciansRoute));
// Only the matrix table is a standalone full-page route; the "new" form lives in
// the detail pane like the detail and edit views.
const isStandalone = $derived(isMatrixRoute);
// Routes that occupy the detail pane (detail, edit, the new form, a group).
const showDetail = $derived(isDetailRoute || isNewRoute || isGroupRoute);

// --- Filters: layout-owned state, retained across detail navigation, and
//     mirrored back to the URL while on the list route. They start from the
//     URL when it carries some (a shared link), else from what this device
//     keeps for the band, else from the defaults. A link from an older app may
//     ask for the past events: the agenda opens on today all the same. ---

const scope = $derived(
    filterScope($currentUser?.id ?? '', page.params.slug ?? ''),
);
// The layout stays while the table shows, and the table may change the
// filters: count the returns from it, before the list renders again.
let backFromTable = $state(0);
let onTable = untrack(() => isMatrixRoute);
$effect.pre(() => {
    const table = isMatrixRoute;
    if (onTable && !table)
        untrack(() => {
            backFromTable++;
            // The back button brings back the list's old address: write the
            // filters shown into it.
            tick().then(syncUrl);
        });
    onTable = table;
});
// Computed again for another band and after a return from the table. Not on
// every address change: a detail page has no filter in its address, and the
// user's own choice must hold there.
let seededReturns = 0;
const seed = $derived.by(() => {
    scope;
    const returns = backFromTable;
    return untrack(() => {
        const back = returns !== seededReturns;
        seededReturns = returns;
        // Back from the table, the filters it kept win over the address.
        if (back) return rememberedFilters(scope) ?? defaultFilters();
        return startingFilters(page.url.searchParams, scope);
    });
});
// Derived, so a new seed shows in the same render; set by the user in between.
let filterStatuses: string[] = $derived(seed.statuses);
let filterTypeIds: string[] = $derived(seed.typeIds);

// With several bands, the list shows the clashes between them, and the user
// may hide them. Kept apart from the filters: the table writes the filters
// and knows nothing of the clashes.
const manyBands = $derived(activeFanfares.length > 1);
let showConflicts = $derived(conflictsShown(scope));

/** Show or hide the clashes, and keep the choice for this band. */
function setShowConflicts(shown: boolean) {
    showConflicts = shown;
    rememberConflicts(scope, shown);
}

/** The lists of the agenda as it opens on today, with the filters. */
function todayKeys(): QueryKey[] {
    const listScope = isAll ? ALL_SCOPE : data.fanfare.slug;
    return (['ended', 'upcoming'] as const).map(
        (filter) =>
            eventListSource(listScope, {
                filter,
                statuses: filterStatuses,
                typeIds: filterTypeIds,
            }).queryKey,
    );
}

/** The event the agenda must load up to, to show `eventId`: none when the
 *  agenda as it opens on today, in the cache, holds it already. */
function reachFor(eventId: string | undefined): string | null {
    if (!eventId) return null;
    const held = todayKeys().some((key) =>
        queryClient
            .getQueryData<InfiniteData<InfinitePage<ListItem>>>(key)
            ?.pages.some((p) => p.items.some((item) => item.id === eventId)),
    );
    return held ? null : eventId;
}

// The event the agenda opened on, when it opened on one: a link, or another
// page of the app. The agenda loads up to it, however far it is from today.
// It stays while the reader moves from event to event, so the lists keep
// their key, and goes with the way back to today. A band switch opens the
// agenda again, and new filters open it on today.
let through = $state(untrack(() => reachFor(page.params.eventId)));
let throughScope = untrack(() => page.params.slug);
let throughFilters = untrack(() =>
    JSON.stringify([filterStatuses, filterTypeIds]),
);
$effect.pre(() => {
    const scope = page.params.slug;
    const filters = JSON.stringify([filterStatuses, filterTypeIds]);
    if (scope !== throughScope) {
        throughScope = scope;
        throughFilters = filters;
        through = untrack(() => reachFor(page.params.eventId));
    } else if (filters !== throughFilters) {
        throughFilters = filters;
        through = null;
    }
});

/** Keep the filters the user just picked for this band. */
function remember() {
    rememberFilters(scope, {
        statuses: filterStatuses,
        typeIds: filterTypeIds,
    });
}

// Serialize the active filters onto a params object. Shared by the list-route
// URL sync and the matrix link, so the latter reflects the filters immediately
// instead of waiting for syncUrl's async goto to land on page.url first.
function applyFilters(params: URLSearchParams) {
    writeFilters(params, { statuses: filterStatuses, typeIds: filterTypeIds });
    params.delete('filter');
}

let filtersOpen = $state(false);

function syncUrl() {
    // Keep the list route bookmarkable; leave detail URLs untouched. While
    // the filters sheet is open, the address waits: replacing it would
    // replace the sheet's own entry, and back would no longer close it.
    if (isDetailRoute || filtersOpen) return;
    const url = new URL(page.url.href);
    applyFilters(url.searchParams);
    goto(url.pathname + url.search, {
        replace: true,
        reset: false,
    });
}

function setStatuses(s: string[]) {
    filterStatuses = s;
    remember();
    syncUrl();
}
function setTypeIds(ids: string[]) {
    filterTypeIds = ids;
    remember();
    syncUrl();
}
/** Back to the default filters, which the band then keeps. */
function resetFilters() {
    const defaults = defaultFilters();
    filterStatuses = defaults.statuses;
    filterTypeIds = defaults.typeIds;
    remember();
    syncUrl();
}

function openMatrix(slug: string) {
    goto(`/fanfare/${slug}/events/matrix`);
}

let matrixHref = $derived.by(() => {
    // Built from filter state (not page.url) so the link carries the current
    // filters right away, even before syncUrl's async goto updates the URL.
    const params = new URLSearchParams();
    applyFilters(params);
    const qs = params.toString();
    return `/fanfare/${data.fanfare?.slug}/events/matrix${qs ? `?${qs}` : ''}`;
});

const filterCount = $derived(activeFilterCount(filterStatuses, filterTypeIds));

// The filters and the table, in the list's header. Both only read, so they
// stay usable offline. The table shows on a phone too, where links usually
// leave the header for the FAB.
const listActions: HeaderAction[] = $derived([
    filtersAction(filterCount, () => {
        filtersOpen = true;
    }),
    isAll
        ? {
              icon: TableProperties,
              label: m.events_tableView(),
              onclick: (event: MouseEvent) => {
                  matrixAnchor = clickedButton(event);
                  matrixPickerOpen = true;
              },
              opensDialog: true,
              offlineSafe: true,
          }
        : {
              icon: TableProperties,
              label: m.events_tableView(),
              href: matrixHref,
              primary: true,
              offlineSafe: true,
          },
]);

let sidebarActions: HeaderAction[] = $derived([
    ...listActions,
    ...(data.musician?.is_board
        ? [
              {
                  icon: Plus,
                  label: m.events_newEvent(),
                  href: `/fanfare/${data.fanfare?.slug}/events/new`,
              },
          ]
        : []),
]);

const listTitle = m.fanfare_navEvents();
setEventListActions(() => listActions);

// Band reactivation lands here with a flash flag; show it, then clean the URL.
let flash = $state('');
$effect(() => {
    const url = new URL(page.url.href);
    if (url.searchParams.has('reactivated')) {
        flash = m.fanfare_bandReactivated();
        url.searchParams.delete('reactivated');
        goto(url.pathname + url.search, { replace: true });
        setTimeout(() => {
            flash = '';
        }, 5000);
    }
});

// --- Swipe navigation: preload neighbor pages for full-page previews ---
// `page.data` is the union of every route's; only the detail route's load
// carries these, which is what isDetailRoute already establishes.
type NeighborIds = {
    previousEventId?: string | null;
    nextEventId?: string | null;
};
// The load may have served a cached copy (ensureDetail), and its neighbours
// with it: read them off the cache entry, which the refresh updates, rather
// than off the load's data, which keeps the copy's. A null there means no
// neighbour; only a missing entry falls back to the load.
const shownEvent = cachedDetail<{
    previous_event_id: string | null;
    next_event_id: string | null;
    event: { group: { id: string } | null };
}>(() =>
    isDetailRoute ? (page.data as { queryKey?: QueryKey }).queryKey : undefined,
);
// On a wide screen, the agenda stays beside an event, so its page has no back
// arrow; an event of a group has one, back to the group's page.
const groupBackHref = $derived.by(() => {
    if (!isDetailRoute || isEventSubpage) return null;
    const group =
        shownEvent.data?.event.group ??
        (page.data as { event?: { group?: { id: string } | null } }).event
            ?.group;
    if (!group) return null;
    return isAll
        ? `/fanfare/${ALL_SCOPE}/events/groups/${group.id}?f=${data.fanfare.slug}`
        : `/fanfare/${data.fanfare.slug}/events/groups/${group.id}`;
});
const previousEventId = $derived(
    !isDetailRoute
        ? null
        : shownEvent.data
          ? shownEvent.data.previous_event_id
          : ((page.data as NeighborIds).previousEventId ?? null),
);
const nextEventId = $derived(
    !isDetailRoute
        ? null
        : shownEvent.data
          ? shownEvent.data.next_event_id
          : ((page.data as NeighborIds).nextEventId ?? null),
);
// The neighbours in the agenda beside the detail, with its filters and in
// time order, across today. In the aggregated view, the next event can be
// another band's. The detail's own neighbours serve when the agenda does not
// hold it, such as an event opened from a link.
/** One side of the agenda, while a detail shows. */
function agendaSide(filter: 'ended' | 'upcoming') {
    return listNeighbors(() => ({
        source: swipes
            ? eventListSource(isAll ? ALL_SCOPE : data.fanfare.slug, {
                  filter,
                  statuses: filterStatuses,
                  typeIds: filterTypeIds,
                  through,
              })
            : null,
        id: page.params.eventId ?? null,
    }));
}
const endedSide = agendaSide('ended');
const upcomingSide = agendaSide('upcoming');
// An event the agenda does not hold, opened from the detail of another one:
// the agenda loads up to it too.
let shownId = untrack(() => page.params.eventId);
$effect(() => {
    const eventId = page.params.eventId;
    if (eventId === shownId) return;
    shownId = eventId;
    untrack(() => {
        if (!eventId || endedSide.found || upcomingSide.found) return;
        through = reachFor(eventId);
    });
});
/** A neighbour's musician list, on the view shown now, while the musician
 *  list shows: the list swipes to the next list, not to the event. */
function onShownPage(href: string | null): string | null {
    if (!href || !isMusiciansRoute) return href;
    const { pathname } = new URL(href, page.url.origin);
    const params = new URLSearchParams({ view: musiciansView.value });
    return `${pathname}/musicians?${params}`;
}

const previousHref = $derived(
    onShownPage(
        neighborItemHref(
            'events',
            agendaNeighbor(
                endedSide,
                upcomingSide,
                'previous',
                previousEventId,
            ),
            { isAll, slug: data.fanfare?.slug ?? '' },
        ),
    ),
);
const nextHref = $derived(
    onShownPage(
        neighborItemHref(
            'events',
            agendaNeighbor(endedSide, upcomingSide, 'next', nextEventId),
            { isAll, slug: data.fanfare?.slug ?? '' },
        ),
    ),
);

// What the previews need, taken from the components that render them rather
// than restated here. `preloadData` answers `Record<string, any>` — it cannot
// know which route was asked for — so the narrowing is asserted once, on the
// way in. Each copy keeps the page it was loaded from: until the next one
// arrives, a copy of the event must not be handed to the musician list, or
// the other way round.
type Preview =
    | {
          path: string;
          kind: 'event';
          data: ComponentProps<typeof EventDetailPage>['data'];
      }
    | {
          path: string;
          kind: 'musicians';
          data: ComponentProps<typeof EventMusiciansPage>['data'];
      };

let previousPreviewData = $state<Preview | null>(null);
let nextPreviewData = $state<Preview | null>(null);

/** The page an address leads to, without the rest of its query. The previews
 *  read the view of the musician list from the shared state, so a change of
 *  view does not load them again. With all the bands, `f` stays: it names
 *  the event's band, which the page needs to load it. */
function pathOf(href: string | null): string | null {
    if (!href) return null;
    const url = new URL(href, page.url.origin);
    const band = url.searchParams.get('f');
    return band
        ? `${url.pathname}?f=${encodeURIComponent(band)}`
        : url.pathname;
}

const previousPath = $derived(pathOf(previousHref));
const nextPath = $derived(pathOf(nextHref));

/** Load the page a swipe would show, as a preview. */
async function loadPreview(path: string): Promise<Preview | null> {
    const result = await preloadData(path);
    if (result.type !== 'loaded' || result.status !== 200) return null;
    const kind = path.split('?')[0].endsWith('/musicians')
        ? 'musicians'
        : 'event';
    return { path, kind, data: result.data } as Preview;
}

$effect(() => {
    const path = previousPath;
    if (!path) {
        previousPreviewData = null;
        return;
    }
    void loadPreview(path).then((loaded) => {
        // A slower answer for a page no longer beside the list is dropped.
        if (loaded && loaded.path === untrack(() => previousPath)) {
            previousPreviewData = loaded;
        }
    });
});

$effect(() => {
    const path = nextPath;
    if (!path) {
        nextPreviewData = null;
        return;
    }
    void loadPreview(path).then((loaded) => {
        if (loaded && loaded.path === untrack(() => nextPath)) {
            nextPreviewData = loaded;
        }
    });
});

// Only the copy of the page a swipe would show now.
const prevPageData = $derived(
    previousPreviewData?.path === previousPath ? previousPreviewData : null,
);
const nextPageData = $derived(
    nextPreviewData?.path === nextPath ? nextPreviewData : null,
);

// Handed to the previews so the committed one declares the header while it
// slides in, rather than the header waiting on the navigation behind it.
let committedSide = $state<'previous' | 'next' | null>(null);

// The boxes the agenda scrolls in beside the detail.
let allPane: HTMLElement | undefined = $state();
let bandPane: HTMLElement | undefined = $state();
</script>

{#snippet previousPreview()}
	{#if prevPageData?.kind === 'musicians'}
		<EventMusiciansPage data={prevPageData.data} preview committed={committedSide === 'previous'} />
	{:else if prevPageData}
		<EventDetailPage data={prevPageData.data} preview committed={committedSide === 'previous'} />
	{/if}
{/snippet}

{#snippet nextPreview()}
	{#if nextPageData?.kind === 'musicians'}
		<EventMusiciansPage data={nextPageData.data} preview committed={committedSide === 'next'} />
	{:else if nextPageData}
		<EventDetailPage data={nextPageData.data} preview committed={committedSide === 'next'} />
	{/if}
{/snippet}

{#snippet filterSheet()}
	<EventFilters
		bind:open={filtersOpen}
		edge="top"
		statuses={filterStatuses}
		onStatusesChange={setStatuses}
		eventTypes={eventTypeOptions()}
		selectedTypeIds={filterTypeIds}
		onTypeIdsChange={setTypeIds}
		{showConflicts}
		onShowConflictsChange={manyBands ? setShowConflicts : undefined}
		onReset={resetFilters}
		onclose={async () => {
			await overlaysSettled();
			syncUrl();
		}}
	/>
{/snippet}

<!-- The agenda. Beside the detail, it scrolls in its pane. -->
{#snippet agendaList(pane: HTMLElement | undefined)}
	<EventList
		aggregated={isAll}
		fanfareSlug={isAll ? '' : data.fanfare.slug}
		currentEventId={page.params.eventId}
		{filterStatuses}
		{filterTypeIds}
		showConflicts={!manyBands || showConflicts}
		onResetFilters={resetFilters}
		{pane}
		bind:through
	/>
{/snippet}

{#if isStandalone}
	{@render children()}
{:else if isAll}
	<div class="list-detail-shell">
		<!-- Master: aggregated list across all bands -->
		<div class="{showDetailAll ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
			<ScopeHeader
				title={m.fanfare_navEvents()}
				onCreate={boardFanfares.length > 0 ? openCreate : undefined}
				createLabel={m.events_newEvent()}
				actions={listActions}
			/>
			<div bind:this={allPane} class="flex-1 relative expanded:overflow-y-auto px-4 pt-3 expanded:pb-4">
				{@render agendaList(allPane)}
			</div>
		</div>

		<!-- Detail pane: the selected event (loaded via ?f), empty on the list -->
		<div data-detail-pane class="{showDetailAll ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
			{#if showDetailAll}
				<MasterDetailHeader isAll fanfare={data.fanfare} paneBackHref={groupBackHref} />
				<DetailPane>
					{#if swipes}
						<SwipeContainer
							fillToBottom
							{previousHref}
							{nextHref}
							previous={prevPageData ? previousPreview : undefined}
							next={nextPageData ? nextPreview : undefined}
							bind:committedSide
						>
							{@render children()}
						</SwipeContainer>
					{:else}
						{@render children()}
					{/if}
				</DetailPane>
			{:else}
				<EmptyState icon={CalendarDays} message={m.events_selectHint()}>
					{#if boardFanfares.length > 0}
						<PaneCreate onclick={openCreate} label={m.events_newEvent()} />
					{/if}
				</EmptyState>
			{/if}
		</div>
	</div>
	{#if !showDetailAll && boardFanfares.length > 0}
		<Fab onclick={openCreate} label={m.events_newEvent()} />
	{/if}
	<CreateMenu bind:open={createMenuOpen} anchor={() => createAnchor} fanfares={boardFanfares} section="events" title={m.events_newEvent()} />
	<FanfarePicker bind:open={matrixPickerOpen} anchor={() => matrixAnchor} fanfares={activeFanfares} title={m.events_tableView()} onpick={openMatrix} />
	{@render filterSheet()}
{:else}
	<div class="list-detail-shell">
		<!-- Master pane: full-width on mobile (list route), persistent sidebar on desktop -->
		<div class="{showDetail ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
			<div class="hidden expanded:block">
				<BandHeader
					fanfare={data.fanfare}
					title={listTitle}
					actions={sidebarActions}
				/>
			</div>
			<div bind:this={bandPane} class="flex-1 relative expanded:overflow-y-auto px-4 pt-3">
				{#if flash}
					<div class="card preset-filled-success-500 p-3 text-sm mb-3">{flash}</div>
				{/if}
				{@render agendaList(bandPane)}
			</div>
		</div>

		<!-- Detail pane: the selected event, or a placeholder on the list route -->
		<div data-detail-pane class="{showDetail ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
			{#if showDetail}
				<MasterDetailHeader
					isAll={false}
					fanfare={data.fanfare}
					paneShowBack={isNewRoute || isEventSubpage || isGroupEditRoute}
					paneBackHref={groupBackHref}
				/>
				<DetailPane>
					{#if swipes}
						<SwipeContainer
							fillToBottom
							{previousHref}
							{nextHref}
							previous={prevPageData ? previousPreview : undefined}
							next={nextPageData ? nextPreview : undefined}
							bind:committedSide
						>
							{@render children()}
						</SwipeContainer>
					{:else}
						{@render children()}
					{/if}
				</DetailPane>
			{:else}
				{@render children()}
			{/if}
		</div>
	</div>

	{#if !showDetail && data.musician.is_board}
		<Fab href="/fanfare/{data.fanfare.slug}/events/new" label={m.events_newEvent()} />
	{/if}
	{@render filterSheet()}
{/if}
