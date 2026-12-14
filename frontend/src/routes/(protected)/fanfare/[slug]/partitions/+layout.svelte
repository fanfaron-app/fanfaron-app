<script lang="ts">
import { FileMusic, ListMusic, Pencil, Plus, Share2 } from '@lucide/svelte';
import { createQuery, type QueryKey } from '@tanstack/svelte-query';
import { type ComponentProps, onDestroy, untrack } from 'svelte';
import { clickedButton } from '#lib/clicked-button.ts';
import BandHeader from '#lib/components/BandHeader.svelte';
import CreateMenu from '#lib/components/CreateMenu.svelte';
import DetailPane from '#lib/components/DetailPane.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import Fab from '#lib/components/Fab.svelte';
import MasterDetailHeader from '#lib/components/MasterDetailHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import PartitionMaster from '#lib/components/PartitionMaster.svelte';
import ScopeHeader from '#lib/components/ScopeHeader.svelte';
import SwipeContainer from '#lib/components/SwipeContainer.svelte';
import { cachedDetail } from '#lib/detail-query.svelte.ts';
import { tunesLength, tunesLine } from '#lib/duration.ts';
import { featureAvailable } from '#lib/features.ts';
import {
    type ListItem,
    listNeighbors,
    neighborItemHref,
    neighborOrFallback,
} from '#lib/list-neighbors.svelte.ts';
import { pieceFilter, pieceListSource } from '#lib/list-sources.ts';
import { ALL_SCOPE, inAggregate, setlistHref } from '#lib/nav.ts';
import { reconcile } from '#lib/offline/library.ts';
import * as m from '#lib/paraglide/messages.js';
import { providePieceNeighbors } from '#lib/piece-neighbors.ts';
import { setlistOptions } from '#lib/queries/setlists.ts';
import { shareThing } from '#lib/share.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { partitionViewer } from '#lib/stores/partitionViewer.svelte.ts';
import { pieceSearch } from '#lib/stores/pieceSearch.svelte.ts';
import { piecesVersion } from '#lib/stores/piecesVersion.ts';
import { setlistSearch } from '#lib/stores/setlistSearch.svelte.ts';
import { transitionSettled } from '#lib/view-transition.ts';
import { afterNavigate, beforeNavigate, preloadData } from '$app/navigation';
import { page } from '$app/state';
import PieceDetailPage from './[pieceId]/+page.svelte';

const { data, children } = $props();

/** A path of this section, with its scope (a band's slug or all of them). */
const SECTION_PATH = /^\/fanfare\/([^/]+)\/partitions(?:\/|$)/;

const isAll = $derived(page.params.slug === ALL_SCOPE);
const showDetailAll = $derived(
    isAll && ('pieceId' in page.params || 'setlistId' in page.params),
);
const allFanfares = $derived(
    $userFanfares.filter(
        (f) => inAggregate(f) && featureAvailable(f, 'partitions'),
    ),
);
const boardFanfares = $derived(
    $userFanfares.filter(
        (f) => inAggregate(f) && f.is_board && featureAvailable(f, 'setlists'),
    ),
);
// The Pieces/Setlists toggle only makes sense when setlists are usable: for a
// mono band when it has the feature enabled, in aggregated when any band does.
// Otherwise the tab would strand the user (mono setlists route redirects away).
const showSetlistsTab = $derived(
    isAll
        ? $userFanfares.some(
              (f) => inAggregate(f) && featureAvailable(f, 'setlists'),
          )
        : featureAvailable(data.fanfare, 'setlists'),
);
let createMenuOpen = $state(false);
/** The button that opened the band picker of the create button. */
let createAnchor: HTMLElement | null = null;
/** Open the band picker of the create button, under the button clicked. */
function openCreate(event: MouseEvent) {
    createAnchor = clickedButton(event);
    createMenuOpen = true;
}

const slug = $derived(data.fanfare?.slug);

// The pieces and setlists views are about what the band plays now: their
// searches and their toggles for the archives start afresh on each visit to
// the section. Another band or scope keeps the archives open or closed, but
// not the search: its words were for the other list. The layout is mounted
// again between a band and all of them, so the reset happens on leaving the
// section, once the next page has replaced this one.
const openPieceArchived = $derived(
    (page.data as { piece?: { is_active?: boolean } }).piece?.is_active ===
        false,
);
// An archived piece opened from elsewhere shows the archives beside it.
if (untrack(() => openPieceArchived)) pieceSearch.showArchived = true;

/** Where the current navigation goes: a scope of this section, or null. */
let nextScope: string | null = null;
beforeNavigate(({ to }) => {
    nextScope = to?.url.pathname.match(SECTION_PATH)?.[1] ?? null;
});
afterNavigate(({ from }) => {
    nextScope = null;
    // Coming from elsewhere is a new visit, even if the last one did not end
    // here: a band switch that ended on an error page keeps the archives.
    if (from && !SECTION_PATH.test(from.url.pathname)) {
        pieceSearch.reset(untrack(() => openPieceArchived));
        setlistSearch.reset();
    }
});
onDestroy(() => {
    if (nextScope === null) {
        pieceSearch.reset();
        setlistSearch.reset();
    } else {
        pieceSearch.clear();
        setlistSearch.clear();
    }
});

// The same layout in another band. Every navigation brings new params, so
// the slug is compared with the last one. Opening a setlist and coming back
// keeps both searches.
let searchedSlug = page.params.slug;
$effect.pre(() => {
    const current = page.params.slug;
    if (current === searchedSlug) return;
    searchedSlug = current;
    untrack(() => {
        pieceSearch.clear();
        setlistSearch.clear();
    });
});

// Keep the offline library in sync on entering the section and whenever a piece
// is added/edited/deleted. reconcile() is a no-op unless keep-all is enabled.
// Reconnecting and coming back to the app are handled by the protected layout,
// which is watching from everywhere rather than only from here.
$effect(() => {
    void $piecesVersion;
    if (!isAll && slug) reconcile(slug);
});

const path = $derived(page.url.pathname);
const setlistParam = $derived(page.url.searchParams.get('setlist'));
const posParam = $derived(page.url.searchParams.get('pos'));

// Piece routes
const isNewRoute = $derived(path.endsWith('/partitions/new'));
const isEditRoute = $derived(path.endsWith('/edit'));
const isPieceDetail = $derived('pieceId' in page.params && !isEditRoute);

// Setlist routes
const isSetlistNew = $derived(path.endsWith('/partitions/setlists/new'));
const isSetlistDetail = $derived('setlistId' in page.params);
const isSetlistSection = $derived(path.includes('/partitions/setlists'));

// Reading a piece within a setlist context (piece route + ?setlist=&pos=)
const readingInSetlist = $derived(isPieceDetail && setlistParam !== null);
const readingPos = $derived(posParam !== null ? Number(posParam) : undefined);

// The new/edit forms join the detail pane like the detail view; only the piece
// detail itself gets swipe-to-neighbor navigation.
const showDetail = $derived(
    isPieceDetail ||
        isNewRoute ||
        isEditRoute ||
        isSetlistDetail ||
        isSetlistNew,
);

// Master pane content: the library pieces, the band's setlists, or — once a
// setlist is opened (consultation, editing or reading a tune) — that setlist's
// ordered tunes. The setlist id comes from the reading query in the former case
// and from the route param in the latter.
const masterMode = $derived(
    readingInSetlist || isSetlistDetail
        ? 'reading'
        : isSetlistSection
          ? 'setlists'
          : 'pieces',
);
const readingSetlistId = $derived(setlistParam ?? page.params.setlistId ?? '');
// While a setlist is open, its identity (name, back link, edit action) lives in
// the master pane header, not in the tune list below it.
// `page.data` is the union of every route's; only the setlist routes carry
// this, and the three shapes below are the three routes that do — a detailed
// setlist, one being edited, and the context a tune is read in.
type SetlistContext = {
    setlist?: {
        name?: string;
        share_code?: string;
        tune_count?: number;
        size?: number;
        items?: unknown[];
    };
};
const readingSetlistName = $derived(
    (page.data as SetlistContext).setlist?.name ?? '',
);
// Tune count comes from the detailed setlist (consultation/edit) or the piece's
// setlist context (reading a tune).
const readingSetlistCount = $derived.by(() => {
    const setlist = (page.data as SetlistContext).setlist;
    return setlist?.tune_count ?? setlist?.size ?? setlist?.items?.length ?? 0;
});
// How long the setlist lasts, from the tunes the reading list shows: the same
// cache entry, so this costs no request of its own.
const readingTunes = createQuery(() => ({
    ...setlistOptions(slug ?? '', readingSetlistId),
    enabled: !!slug && !!readingSetlistId,
}));
const readingLength = $derived(tunesLength(readingTunes.data?.items ?? []));
// The count from the same tunes as the total once they are loaded, so the two
// always agree.
const readingSubtitle = $derived(
    tunesLine(
        readingTunes.data?.items.length ?? readingSetlistCount,
        readingLength,
    ),
);
const readingListHref = $derived(
    isAll
        ? '/fanfare/all/partitions/setlists'
        : `/fanfare/${slug}/partitions/setlists`,
);
const readingEditHref = $derived(
    setlistHref({ isAll, slug, setlistId: readingSetlistId, edit: true }),
);
// Only the band gets an "Edit setlist" entry in the reading master header.
const readingCanEdit = $derived(
    isAll
        ? ($userFanfares.find((f) => f.slug === slug)?.is_board ?? false)
        : (data.musician?.is_board ?? false),
);
const readingActions: HeaderAction[] = $derived([
    // Only with a band: the link to a setlist goes through its band.
    ...(slug
        ? [
              {
                  icon: Share2,
                  label: m.setlists_shareSetlist(),
                  onclick: () =>
                      shareThing({
                          slug,
                          kind: 'setlist',
                          id: readingSetlistId,
                          code: (page.data as SetlistContext).setlist
                              ?.share_code,
                          title: readingSetlistName,
                          text: m.setlists_tuneCount({
                              count: readingSetlistCount,
                          }),
                      }),
                  // Works offline: the code is in the copy the app keeps.
                  offlineSafe: true,
              },
          ]
        : []),
    ...(readingCanEdit
        ? [
              {
                  icon: Pencil,
                  label: m.setlists_editSetlist(),
                  href: readingEditHref,
              },
          ]
        : []),
]);

// Aggregated "all" scope create: pieces (any band) vs setlists (board only).
const createSection = $derived(
    masterMode === 'setlists' ? 'partitions/setlists' : 'partitions',
);
const createFanfares = $derived(
    masterMode === 'setlists' ? boardFanfares : allFanfares,
);
const createLabel = $derived(
    masterMode === 'setlists'
        ? m.setlists_newSetlist()
        : m.partitions_newPiece(),
);
const canCreate = $derived(
    masterMode !== 'reading' && createFanfares.length > 0,
);

const masterActions: HeaderAction[] = $derived(
    masterMode === 'setlists'
        ? [
              setlistSearch.archivesToggle(),
              ...(data.musician?.is_board
                  ? [
                        {
                            icon: Plus,
                            label: m.setlists_newSetlist(),
                            href: `/fanfare/${slug}/partitions/setlists/new`,
                        },
                    ]
                  : []),
          ]
        : masterMode === 'reading'
          ? []
          : [
                pieceSearch.archivesToggle(),
                {
                    icon: Plus,
                    label: m.partitions_newPiece(),
                    href: `/fanfare/${slug}/partitions/new`,
                },
            ],
);
// Back on the Pieces tab, both searches start afresh. Reading a setlist and
// coming back to the setlists keeps theirs.
// svelte-ignore state_referenced_locally
let shownMode = masterMode;
$effect.pre(() => {
    const mode = masterMode;
    if (mode === shownMode) return;
    shownMode = mode;
    if (mode !== 'pieces') return;
    untrack(() => {
        pieceSearch.reset(openPieceArchived);
        setlistSearch.reset();
    });
});

// The archives say so in the title, as the header's toggle alone says little
// on a phone.
const archivesShown = $derived(
    masterMode === 'pieces'
        ? pieceSearch.showArchived
        : masterMode === 'setlists' && setlistSearch.showArchived,
);
const masterTitle = $derived(
    archivesShown ? m.partitions_headingArchived() : m.partitions_heading(),
);

// The pieces list and the setlists search from their header; a setlist being
// read does not.
const masterSearch = $derived(
    masterMode === 'pieces'
        ? pieceSearch
        : masterMode === 'setlists'
          ? setlistSearch
          : null,
);

// Same union, narrowed by isPieceDetail just as above.
type NeighborIds = { previousId?: string | null; nextId?: string | null };
// The load may have served a cached copy (ensureDetail), and its neighbours
// with it: read them off the cache entry, which the refresh updates, rather
// than off the load's data, which keeps the copy's. A null there means no
// neighbour; only a missing entry falls back to the load.
const shown = cachedDetail<{
    previous_id: string | null;
    next_id: string | null;
}>(() =>
    isPieceDetail ? (page.data as { queryKey?: QueryKey }).queryKey : undefined,
);
const previousId = $derived(
    !isPieceDetail
        ? null
        : shown.data
          ? shown.data.previous_id
          : ((page.data as NeighborIds).previousId ?? null),
);
const nextId = $derived(
    !isPieceDetail
        ? null
        : shown.data
          ? shown.data.next_id
          : ((page.data as NeighborIds).nextId ?? null),
);

// In the library, the neighbours of the list beside the piece, with its search
// and its archives: in the aggregated view, a swipe goes on to the next
// band's piece. In a setlist, the piece's own neighbours follow the setlist.
const fromList = listNeighbors(() => ({
    source:
        isPieceDetail && !readingInSetlist
            ? pieceListSource(
                  isAll ? ALL_SCOPE : (slug ?? ''),
                  pieceSearch.query,
                  pieceFilter(pieceSearch),
              )
            : null,
    id: page.params.pieceId ?? null,
}));

// While reading in a setlist, neighbor links carry the setlist context so the
// next/previous stay in setlist order rather than the alphabetical library.
function pieceHref(item: ListItem | null, deltaPos: number): string | null {
    const params = new URLSearchParams();
    if (readingInSetlist && readingPos !== undefined) {
        params.set('setlist', setlistParam ?? '');
        params.set('pos', String(readingPos + deltaPos));
    }
    return neighborItemHref('partitions', item, {
        isAll,
        slug: slug ?? '',
        params,
    });
}

const previousHref = $derived(
    pieceHref(neighborOrFallback(fromList, 'previous', previousId), -1),
);
const nextHref = $derived(
    pieceHref(neighborOrFallback(fromList, 'next', nextId), 1),
);

// The piece page's reader goes where the swipe does.
providePieceNeighbors({
    get previousHref() {
        return previousHref;
    },
    get nextHref() {
        return nextHref;
    },
});

// What the preview needs, taken from the component that renders it rather than
// restated here. `preloadData` answers `Record<string, any>`, so the narrowing
// is asserted once, on the way in.
type PreviewData = ComponentProps<typeof PieceDetailPage>['data'];

let prevPageData: PreviewData | null = $state(null);
let nextPageData: PreviewData | null = $state(null);

/** Load a neighbor for its swipe preview. The preview mounts as soon as its
 *  data lands, so the data waits for the view transition to end: mounting
 *  it during the animation drops frames. Each preview then mounts in a task
 *  of its own. Otherwise both mount in the frame that ends the transition,
 *  and that frame grows long. */
async function loadPreview(href: string): Promise<PreviewData | null> {
    const result = await preloadData(href);
    if (result.type !== 'loaded' || result.status !== 200) return null;
    await transitionSettled();
    await new Promise((resolve) => setTimeout(resolve));
    return result.data as PreviewData;
}

// The neighbor can change while its preview loads. A late answer for the
// old one is dropped. A neighbor that fails to load clears the preview, so
// the swipe never shows the piece from before.
$effect(() => {
    const href = previousHref;
    if (!href) {
        prevPageData = null;
        return;
    }
    loadPreview(href).then((data) => {
        if (href === previousHref) prevPageData = data;
    });
});

$effect(() => {
    const href = nextHref;
    if (!href) {
        nextPageData = null;
        return;
    }
    loadPreview(href).then((data) => {
        if (href === nextHref) nextPageData = data;
    });
});

// Handed to the previews so the committed one declares the header while it
// slides in, rather than the header waiting on the navigation behind it.
let committedSide = $state<'previous' | 'next' | null>(null);
</script>

{#snippet previousPreview()}
	{#if prevPageData}
		<PieceDetailPage data={prevPageData} preview committed={committedSide === 'previous'} />
	{/if}
{/snippet}

{#snippet nextPreview()}
	{#if nextPageData}
		<PieceDetailPage data={nextPageData} preview committed={committedSide === 'next'} />
	{/if}
{/snippet}

{#if isAll}
	<div class="list-detail-shell">
		<!-- Master: aggregated pieces/setlists across all bands -->
		<div class="{showDetailAll ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
			{#if masterMode === 'reading'}
				<ScopeHeader title={readingSetlistName} subtitle={readingSubtitle} backHref={readingListHref} actions={readingActions} />
			{:else}
				<ScopeHeader
					title={archivesShown ? m.partitions_headingArchived() : m.fanfare_navPartitions()}
					onCreate={canCreate ? openCreate : undefined}
					{createLabel}
					actions={masterMode === 'pieces' ? [pieceSearch.archivesToggle()] : masterMode === 'setlists' ? [setlistSearch.archivesToggle()] : []}
					search={masterSearch}
				/>
			{/if}
			<div class="flex-1 relative expanded:overflow-y-auto px-4 pt-3 expanded:pb-4">
				<PartitionMaster
					aggregated
					fanfareSlug={slug}
					mode={masterMode}
					showSetlists={showSetlistsTab}
					{readingSetlistId}
					{readingPos}
				/>
			</div>
		</div>

		<!-- Detail pane: the selected piece/setlist (loaded via ?f). Inside a
		     setlist, the master shows its tunes with the way back to the
		     setlists: the pane has no back arrow of its own. -->
		<div data-detail-pane class="{showDetailAll ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
			{#if showDetailAll}
				<MasterDetailHeader isAll fanfare={data.fanfare} paneShowBack={isEditRoute} {previousHref} {nextHref} />
				<DetailPane>
					{#if isPieceDetail}
						<SwipeContainer
							fillToBottom
							guardOverlay
							eager={!partitionViewer.open}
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
				<EmptyState
					icon={masterMode === 'setlists' ? ListMusic : FileMusic}
					message={masterMode === 'setlists' ? m.setlists_selectHint() : m.partitions_selectHint()}
				>
					{#if canCreate}
						<PaneCreate onclick={openCreate} label={createLabel} />
					{/if}
				</EmptyState>
			{/if}
		</div>
	</div>
	{#if !showDetailAll && canCreate}
		<Fab onclick={openCreate} label={createLabel} />
	{/if}
	<CreateMenu bind:open={createMenuOpen} anchor={() => createAnchor} fanfares={createFanfares} section={createSection} title={createLabel} />
{:else}
<div class="list-detail-shell">
	<!-- Master pane: full-width on mobile (list route), persistent sidebar on desktop -->
	<div class="{showDetail ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
		<div class="hidden expanded:block">
			{#if masterMode === 'reading'}
				<BandHeader
					fanfare={data.fanfare}
					title={readingSetlistName}
					subtitle={readingSubtitle}
					backHref={readingListHref}
					actions={readingActions}
				/>
			{:else}
				<BandHeader
					fanfare={data.fanfare}
					title={masterTitle}
					actions={masterActions}
					search={masterSearch}
				/>
			{/if}
		</div>
		<div class="flex-1 relative expanded:overflow-y-auto px-4 pt-3">
			<PartitionMaster
				fanfareSlug={slug}
				mode={masterMode}
				showSetlists={showSetlistsTab}
				{readingSetlistId}
				{readingPos}
			/>
		</div>
	</div>

	<!-- Detail pane: the selected piece/setlist, or a placeholder on the list route -->
	<div data-detail-pane class="{showDetail ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
		{#if showDetail}
			<MasterDetailHeader
				isAll={false}
				fanfare={data.fanfare}
				paneShowBack={isNewRoute || isEditRoute || isSetlistNew}
				{previousHref}
				{nextHref}
			/>
			<DetailPane>
				{#if isPieceDetail}
					<SwipeContainer
						fillToBottom
						guardOverlay
						eager={!partitionViewer.open}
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
	{#if masterMode === 'setlists'}
		{#if data.musician.is_board}
			<Fab href="/fanfare/{slug}/partitions/setlists/new" label={m.setlists_newSetlist()} />
		{/if}
	{:else}
		<Fab href="/fanfare/{slug}/partitions/new" label={m.partitions_newPiece()} />
	{/if}
{/if}
{/if}
