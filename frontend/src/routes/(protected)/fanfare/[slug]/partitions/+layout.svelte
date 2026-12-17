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
import { setlistLength, tunesLength, tunesLine } from '#lib/duration.ts';
import { featureAvailable } from '#lib/features.ts';
import {
    type ListItem,
    listNeighbors,
    neighborItemHref,
    neighborOrFallback,
} from '#lib/list-neighbors.svelte.ts';
import { findListItem } from '#lib/list-query.ts';
import { pieceFilter, pieceListSource } from '#lib/list-sources.ts';
import { ALL_SCOPE, inAggregate, setlistHref } from '#lib/nav.ts';
import { reconcile } from '#lib/offline/library.ts';
import * as m from '#lib/paraglide/messages.js';
import { providePieceNeighbors } from '#lib/piece-neighbors.ts';
import type { SetlistContext } from '#lib/pieces.ts';
import { type SetlistSummary, setlistOptions } from '#lib/queries/setlists.ts';
import { loadDetail } from '#lib/query.ts';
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
        pieceSearch.reset();
        setlistSearch.reset();
        untrack(checkArchived);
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
// The piece shown or edited, read off its cache entry, which the refresh
// updates: its neighbours, whether it is archived, and the setlist it is read
// in. Undefined until it lands.
const shown = cachedDetail<{
    previous_id: string | null;
    next_id: string | null;
    is_active: boolean;
    setlist?: SetlistContext | null;
}>(() =>
    'pieceId' in page.params
        ? (page.data as { queryKey?: QueryKey }).queryKey
        : undefined,
);
// An archived piece opened from elsewhere shows the archives beside it, once
// it is known to be archived: from its row in a list, or from the piece itself
// once it lands. Another piece opened meanwhile ends the check.
let archiveCheck = $state<string | null>(null);
/** Look whether the piece opened on a new visit is archived. */
function checkArchived() {
    archiveCheck = page.params.pieceId ?? null;
}
untrack(checkArchived);
$effect(() => {
    const id = archiveCheck;
    if (!id) return;
    if (page.params.pieceId !== id) {
        archiveCheck = null;
        return;
    }
    const active =
        findListItem<{ id: string; is_active: boolean }>(['pieces'], id)
            ?.is_active ?? shown.data?.is_active;
    if (active === undefined) return;
    archiveCheck = null;
    if (!active) pieceSearch.showArchived = true;
});

// Told to the list beside the piece, which shows the archives for it.
// Undefined while the piece loads, or loads again after an edit.
const currentPieceArchived = $derived(
    shown.data ? shown.data.is_active === false : undefined,
);

const readingSetlistId = $derived(setlistParam ?? page.params.setlistId ?? '');
// While a setlist is open, its identity (name, back link, edit action) lives in
// the master pane header, not in the tune list below it. It comes from the
// setlist's tunes: the same cache entry as the setlist pages, and the reading
// list beside them. Until they land, from the list of setlists, or from the
// context a tune is read in.
const readingTunes = createQuery(() => ({
    ...setlistOptions(slug ?? '', readingSetlistId),
    enabled: !!slug && !!readingSetlistId,
}));
const readingSeed = $derived(
    masterMode === 'reading'
        ? findListItem<SetlistSummary>(['setlists'], readingSetlistId)
        : undefined,
);
const readingContext = $derived(
    readingInSetlist ? shown.data?.setlist : undefined,
);
const readingSetlistName = $derived(
    readingTunes.data?.name ?? readingSeed?.name ?? readingContext?.name ?? '',
);
const readingSetlistCount = $derived(
    readingTunes.data?.items.length ??
        readingSeed?.tune_count ??
        readingContext?.size ??
        0,
);
// How long the setlist lasts, from the tunes once they are loaded, so the
// count and the total always agree.
const readingLength = $derived(
    readingTunes.data
        ? tunesLength(readingTunes.data.items)
        : readingSeed
          ? setlistLength(readingSeed)
          : null,
);
const readingSubtitle = $derived(tunesLine(readingSetlistCount, readingLength));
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
                          code:
                              readingTunes.data?.share_code ??
                              readingSeed?.share_code ??
                              readingContext?.share_code,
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
        pieceSearch.reset();
        setlistSearch.reset();
        checkArchived();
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

// A null there means no neighbour, as does a piece not loaded yet.
const previousId = $derived(
    isPieceDetail ? (shown.data?.previous_id ?? null) : null,
);
const nextId = $derived(isPieceDetail ? (shown.data?.next_id ?? null) : null);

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

/** Load a neighbor for its swipe preview. The piece page opens before its
 *  piece (startDetail): the preview waits for the piece, and none shows for
 *  a piece that is gone or out of reach, as for a load that failed. The
 *  preview mounts as soon as its data lands, so the data waits for the view
 *  transition to end: mounting it during the animation drops frames. Each
 *  preview then mounts in a task of its own. Otherwise both mount in the
 *  frame that ends the transition, and that frame grows long. */
async function loadPreview(href: string): Promise<PreviewData | null> {
    const result = await preloadData(href);
    if (result.type !== 'loaded' || result.status !== 200) return null;
    const { queryKey, path: apiPath } = result.data as PreviewData;
    if (!(await loadDetail(queryKey, apiPath))) return null;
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
					{currentPieceArchived}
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
				{currentPieceArchived}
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
