<script lang="ts">
import { Megaphone, Plus } from '@lucide/svelte';
import type { ComponentProps } from 'svelte';
import { clickedButton } from '#lib/clicked-button.ts';
import AnnouncementList from '#lib/components/AnnouncementList.svelte';
import BandHeader from '#lib/components/BandHeader.svelte';
import CreateMenu from '#lib/components/CreateMenu.svelte';
import DetailPane from '#lib/components/DetailPane.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import Fab from '#lib/components/Fab.svelte';
import MasterDetailHeader from '#lib/components/MasterDetailHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import ScopeHeader from '#lib/components/ScopeHeader.svelte';
import SwipeContainer from '#lib/components/SwipeContainer.svelte';
import { featureAvailable } from '#lib/features.ts';
import {
    listNeighbors,
    neighborItemHref,
    neighborOrFallback,
} from '#lib/list-neighbors.svelte.ts';
import { announcementListSource } from '#lib/list-sources.ts';
import { ALL_SCOPE, inAggregate } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { loadDetail } from '#lib/query.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { preloadData } from '$app/navigation';
import { page } from '$app/state';
import AnnouncementPage from './[announcementId]/+page.svelte';

const { data, children } = $props();

const isAll = $derived(page.params.slug === ALL_SCOPE);
const showDetailAll = $derived(isAll && 'announcementId' in page.params);
const boardFanfares = $derived(
    $userFanfares.filter(
        (f) =>
            inAggregate(f) &&
            f.is_board &&
            featureAvailable(f, 'announcements'),
    ),
);
let createMenuOpen = $state(false);
/** The button that opened the band picker of the create button. */
let createAnchor: HTMLElement | null = null;
/** Open the band picker of the create button, under the button clicked. */
function openCreate(event: MouseEvent) {
    createAnchor = clickedButton(event);
    createMenuOpen = true;
}

let sidebarActions: HeaderAction[] = $derived(
    data.musician?.is_board
        ? [
              {
                  icon: Plus,
                  label: m.announcements_newAnnouncement(),
                  href: `/fanfare/${data.fanfare?.slug}/announcements/new`,
              },
          ]
        : [],
);

const isDetailRoute = $derived('announcementId' in page.params);
const isNewRoute = $derived(page.url.pathname.endsWith('/announcements/new'));
const isEditRoute = $derived(page.url.pathname.endsWith('/edit'));
// Routes that occupy the detail pane (detail, edit, and the new form).
const showDetail = $derived(isDetailRoute || isNewRoute);

// Swipe navigation: the neighbours of the list beside the detail, so that in
// the aggregated view a swipe goes on to the next band's announcement.
const fromList = listNeighbors(() => ({
    source:
        isDetailRoute && !isEditRoute
            ? announcementListSource(isAll ? ALL_SCOPE : data.fanfare.slug)
            : null,
    id: page.params.announcementId ?? null,
}));

/** What the detail route's load streams once the page has rendered: the
 *  neighbours in the band, used when the list does not hold the detail. */
interface Neighbors {
    previous: { id: string } | null;
    next: { id: string } | null;
}

let previousId: string | null = $state(null);
let nextId: string | null = $state(null);

$effect(() => {
    previousId = null;
    nextId = null;
    if (!isDetailRoute) return;
    // Guarded by isDetailRoute just above: only the detail route's load
    // streams this, and `page.data` is the union of every route's.
    const neighbors = (page.data as { neighbors?: Promise<Neighbors> })
        .neighbors;
    if (!neighbors) return;
    // A page left before its neighbours arrive must not set them for the next.
    let current = true;
    neighbors.then((n) => {
        if (!current) return;
        previousId = n.previous?.id ?? null;
        nextId = n.next?.id ?? null;
    });
    return () => {
        current = false;
    };
});

const previousHref = $derived(
    neighborItemHref(
        'announcements',
        neighborOrFallback(fromList, 'previous', previousId),
        { isAll, slug: data.fanfare?.slug ?? '' },
    ),
);
const nextHref = $derived(
    neighborItemHref(
        'announcements',
        neighborOrFallback(fromList, 'next', nextId),
        { isAll, slug: data.fanfare?.slug ?? '' },
    ),
);

// What the preview needs, taken from the component that renders it rather than
// restated here. `preloadData` answers `Record<string, any>` — it cannot know
// which route was asked for — so the narrowing is asserted once, on the way in,
// where the href that decided it is still in view.
type PreviewData = ComponentProps<typeof AnnouncementPage>['data'];

let prevPageData: PreviewData | null = $state(null);
let nextPageData: PreviewData | null = $state(null);

/** Load the page a swipe would show, as a preview. The announcement page
 *  opens before its data (startDetail): its preview waits for it. None
 *  shows for one that is gone, as for a load that failed. */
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
		<AnnouncementPage data={prevPageData} preview committed={committedSide === 'previous'} />
	{/if}
{/snippet}

{#snippet nextPreview()}
	{#if nextPageData}
		<AnnouncementPage data={nextPageData} preview committed={committedSide === 'next'} />
	{/if}
{/snippet}

{#if isAll}
	<div class="list-detail-shell">
		<!-- Master: aggregated list across all bands -->
		<div class="{showDetailAll ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
			<ScopeHeader
				title={m.fanfare_navAnnouncements()}
				onCreate={boardFanfares.length > 0 ? openCreate : undefined}
				createLabel={m.announcements_newAnnouncement()}
			/>
			<div class="flex-1 relative expanded:overflow-y-auto px-4 pt-3 expanded:pb-4">
				<AnnouncementList aggregated fanfareSlug="" currentAnnouncementId={page.params.announcementId} />
			</div>
		</div>

		<!-- Detail pane: the selected announcement (loaded via ?f) -->
		<div data-detail-pane class="{showDetailAll ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
			{#if showDetailAll}
				<MasterDetailHeader isAll fanfare={data.fanfare} />
				<DetailPane>
					{#if isDetailRoute && !isEditRoute}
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
				<EmptyState icon={Megaphone} message={m.announcements_selectHint()}>
					{#if boardFanfares.length > 0}
						<PaneCreate onclick={openCreate} label={m.announcements_newAnnouncement()} />
					{/if}
				</EmptyState>
			{/if}
		</div>
	</div>
	{#if !showDetailAll && boardFanfares.length > 0}
		<Fab onclick={openCreate} label={m.announcements_newAnnouncement()} />
	{/if}
	<CreateMenu bind:open={createMenuOpen} anchor={() => createAnchor} fanfares={boardFanfares} section="announcements" title={m.announcements_newAnnouncement()} />
{:else}
<div class="list-detail-shell">
	<!-- Master pane: full-width on mobile (list route), persistent sidebar on desktop -->
	<div class="{showDetail ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
		<div class="hidden expanded:block">
			<BandHeader
				fanfare={data.fanfare}
				title={m.announcements_heading()}
				actions={sidebarActions}
			/>
		</div>
		<div class="flex-1 relative expanded:overflow-y-auto px-4 pt-3">
			<AnnouncementList
				fanfareSlug={data.fanfare.slug}
				currentAnnouncementId={page.params.announcementId}
			/>
		</div>
	</div>

	<!-- Detail pane: the selected announcement, or a placeholder on the list route -->
	<div data-detail-pane class="{showDetail ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
		{#if showDetail}
			<MasterDetailHeader
				isAll={false}
				fanfare={data.fanfare}
				paneShowBack={isNewRoute || isEditRoute}
			/>
			<DetailPane>
				{#if isDetailRoute && !isEditRoute}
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
	<Fab
		href="/fanfare/{data.fanfare.slug}/announcements/new"
		label={m.announcements_newAnnouncement()}
	/>
{/if}
{/if}
