<script lang="ts">
import { Plus, ReceiptEuro } from '@lucide/svelte';
import type { QueryKey } from '@tanstack/svelte-query';
import type { ComponentProps } from 'svelte';
import { clickedButton } from '#lib/clicked-button.ts';
import BandHeader from '#lib/components/BandHeader.svelte';
import CreateMenu from '#lib/components/CreateMenu.svelte';
import DetailPane from '#lib/components/DetailPane.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import ExpenseMaster from '#lib/components/ExpenseMaster.svelte';
import Fab from '#lib/components/Fab.svelte';
import MasterDetailHeader from '#lib/components/MasterDetailHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import ScopeHeader from '#lib/components/ScopeHeader.svelte';
import SwipeContainer from '#lib/components/SwipeContainer.svelte';
import { cachedDetail } from '#lib/detail-query.svelte.ts';
import { claimsInOrder } from '#lib/expenses.ts';
import { featureAvailable } from '#lib/features.ts';
import {
    type ListItem,
    listNeighbors,
    neighborItemHref,
    neighborOrFallback,
    neighborsIn,
} from '#lib/list-neighbors.svelte.ts';
import { expenseListFilters, expenseListSource } from '#lib/list-sources.ts';
import { ALL_SCOPE, inAggregate } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { loadDetail, qk } from '#lib/query.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { preloadData } from '$app/navigation';
import { page } from '$app/state';
import ExpenseDetailPage from './[expenseId]/+page.svelte';

const { data, children } = $props();

const isAll = $derived(page.params.slug === ALL_SCOPE);
// The detail pane opens for a single claim as well as the by-musician/by-event
// drill-downs, all loaded via ?f within the aggregated scope.
const showDetailAll = $derived(
    isAll &&
        ('expenseId' in page.params ||
            'musicianId' in page.params ||
            'eventId' in page.params),
);
const allFanfares = $derived(
    $userFanfares.filter(
        (f) => inAggregate(f) && featureAvailable(f, 'expenses'),
    ),
);
const hasBoardFanfare = $derived(
    $userFanfares.some((f) => inAggregate(f) && f.is_board),
);
let createMenuOpen = $state(false);
/** The button that opened the band picker of the create button. */
let createAnchor: HTMLElement | null = null;
/** Open the band picker of the create button, under the button clicked. */
function openCreate(event: MouseEvent) {
    createAnchor = clickedButton(event);
    createMenuOpen = true;
}

const isListRoute = $derived(
    /\/expenses(\/by-musician|\/by-event)?$/.test(page.url.pathname),
);
// Everything but the list occupies the detail pane: detail, edit, grouping
// views, and the new form.
const showDetail = $derived(!isListRoute);
const isClaimRoute = $derived('expenseId' in page.params);
const isEditRoute = $derived(page.url.pathname.endsWith('/edit'));

const masterActions: HeaderAction[] = $derived([
    {
        icon: Plus,
        label: m.expenses_newExpense(),
        href: `/fanfare/${data.fanfare?.slug}/expenses/new`,
    },
]);

// Swipe navigation: preload neighbor pages, preserving the active filters.
// The aggregated scope's ?f is stripped here and re-added by neighborHref.
const neighborParams = $derived.by(() => {
    const p = new URLSearchParams(page.url.search);
    p.delete('f');
    return p;
});
// The claim's neighbours, read off its cache entry, which a refresh updates.
// A null there means no neighbour.
const shown = cachedDetail<{
    previous_id: string | null;
    next_id: string | null;
}>(() =>
    isClaimRoute ? (page.data as { queryKey?: QueryKey }).queryKey : undefined,
);
const previousId = $derived(
    isClaimRoute ? (shown.data?.previous_id ?? null) : null,
);
const nextId = $derived(isClaimRoute ? (shown.data?.next_id ?? null) : null);
// The board's master shows the musicians and the events, a member's their
// claims. One value decides it, for the master and for the swipe below.
const boardMaster = $derived(
    isAll ? hasBoardFanfare : (data.musician?.is_board ?? false),
);
// A member's swipe follows the claims listed beside the claim, and in the
// aggregated view goes on to the next band's claim.
const fromList = listNeighbors(() => ({
    source:
        isClaimRoute && !isEditRoute && !boardMaster
            ? expenseListSource(
                  isAll ? ALL_SCOPE : data.fanfare.slug,
                  expenseListFilters(page.url),
              )
            : null,
    id: page.params.expenseId ?? null,
}));
// The board reaches a claim from a musician's or an event's claims, whose
// filters the claim's address carries, so the claim's own neighbours follow
// them. Both pages show the pending claims first: the swipe follows that
// order, read off the page's copy.
const drillDown = $derived.by(() => {
    const params = page.url.searchParams;
    const view = params.get('view');
    const musicianId = view === 'musician' ? params.get('musician_id') : null;
    if (musicianId) return { view: 'by-musician', musicianId };
    const eventId = view === 'event' ? params.get('event_id') : null;
    if (eventId) return { view: 'by-event', eventId };
    return null;
});
const drillDownClaims = cachedDetail<{
    items: (ListItem & { status: string })[];
}>(() =>
    isClaimRoute && boardMaster && drillDown && data.fanfare
        ? qk.expenses(data.fanfare.slug, drillDown)
        : undefined,
);
const fromDrillDown = $derived(
    neighborsIn(
        drillDownClaims.data
            ? claimsInOrder(drillDownClaims.data.items)
            : undefined,
        page.params.expenseId ?? null,
    ),
);
const shownList = $derived(boardMaster ? fromDrillDown : fromList);
const previousHref = $derived(
    neighborItemHref(
        'expenses',
        neighborOrFallback(shownList, 'previous', previousId),
        { isAll, slug: data.fanfare?.slug ?? '', params: neighborParams },
    ),
);
const nextHref = $derived(
    neighborItemHref(
        'expenses',
        neighborOrFallback(shownList, 'next', nextId),
        {
            isAll,
            slug: data.fanfare?.slug ?? '',
            params: neighborParams,
        },
    ),
);

// What the preview needs, taken from the component that renders it rather than
// restated here. `preloadData` answers `Record<string, any>`, so the narrowing
// is asserted once, on the way in.
type PreviewData = ComponentProps<typeof ExpenseDetailPage>['data'];

let prevPageData: PreviewData | null = $state(null);
let nextPageData: PreviewData | null = $state(null);

/** Load the page a swipe would show, as a preview. The claim page opens
 *  before its data (startDetail): its preview waits for it. None shows for
 *  one that is gone, as for a load that failed. */
async function loadPreview(href: string): Promise<PreviewData | null> {
    const result = await preloadData(href);
    if (result.type !== 'loaded' || result.status !== 200) return null;
    const data = result.data as PreviewData;
    return (await loadDetail(data.queryKey, data.path)) ? data : null;
}

// The preview of the page beside, or none until it loads: never the page
// that was beside the one before. A slower answer for a page no longer
// beside is dropped.
$effect(() => {
    const href = previousHref;
    prevPageData = null;
    if (!href) return;
    let current = true;
    void loadPreview(href).then((loaded) => {
        if (current) prevPageData = loaded;
    });
    return () => {
        current = false;
    };
});

$effect(() => {
    const href = nextHref;
    nextPageData = null;
    if (!href) return;
    let current = true;
    void loadPreview(href).then((loaded) => {
        if (current) nextPageData = loaded;
    });
    return () => {
        current = false;
    };
});

// Handed to the previews so the committed one declares the header while it
// slides in, rather than the header waiting on the navigation behind it.
let committedSide = $state<'previous' | 'next' | null>(null);
</script>

{#snippet previousPreview()}
	{#if prevPageData}
		<ExpenseDetailPage data={prevPageData} preview committed={committedSide === 'previous'} />
	{/if}
{/snippet}

{#snippet nextPreview()}
	{#if nextPageData}
		<ExpenseDetailPage data={nextPageData} preview committed={committedSide === 'next'} />
	{/if}
{/snippet}

{#if isAll}
	<div class="list-detail-shell">
		<!-- Master: aggregated list across all bands -->
		<div class="{showDetailAll ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
			<ScopeHeader
				title={m.fanfare_navExpenses()}
				onCreate={allFanfares.length > 0 ? openCreate : undefined}
				createLabel={m.expenses_newExpense()}
			/>
			<div class="flex-1 relative expanded:overflow-y-auto px-4 pt-3 expanded:pb-4">
				<ExpenseMaster aggregated fanfareSlug="" isBoard={boardMaster} currentExpenseId={page.params.expenseId} />
			</div>
		</div>

		<!-- Detail pane: the selected claim (loaded via ?f) -->
		<div data-detail-pane class="{showDetailAll ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
			{#if showDetailAll}
				<MasterDetailHeader isAll fanfare={data.fanfare} paneShowBack={true} />
				<DetailPane>
					{#if isClaimRoute && !isEditRoute}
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
				<EmptyState icon={ReceiptEuro} message={m.expenses_selectHint()}>
					{#if allFanfares.length > 0}
						<PaneCreate onclick={openCreate} label={m.expenses_newExpense()} />
					{/if}
				</EmptyState>
			{/if}
		</div>
	</div>
	{#if !showDetailAll && allFanfares.length > 0}
		<Fab onclick={openCreate} label={m.expenses_newExpense()} />
	{/if}
	<CreateMenu bind:open={createMenuOpen} anchor={() => createAnchor} fanfares={allFanfares} section="expenses" title={m.expenses_newExpense()} />
{:else}
<div class="list-detail-shell">
	<!-- Master pane: full-width on mobile (list route), persistent sidebar on desktop -->
	<div class="{showDetail ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
		<div class="hidden expanded:block">
			<BandHeader
				fanfare={data.fanfare}
				title={m.expenses_heading()}
				actions={masterActions}
			/>
		</div>
		<div class="flex-1 relative expanded:overflow-y-auto px-4 pt-3">
			<ExpenseMaster
				fanfareSlug={data.fanfare.slug}
				isBoard={boardMaster}
				currentExpenseId={page.params.expenseId}
			/>
		</div>
	</div>

	<!-- Detail pane: the selected claim, or a placeholder on the list route -->
	<div data-detail-pane class="{showDetail ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
		{#if showDetail}
			<MasterDetailHeader isAll={false} fanfare={data.fanfare} paneShowBack={true} />
			<DetailPane>
				{#if isClaimRoute && !isEditRoute}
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

{#if !showDetail}
	<Fab
		href="/fanfare/{data.fanfare.slug}/expenses/new"
		label={m.expenses_newExpense()}
	/>
{/if}
{/if}
