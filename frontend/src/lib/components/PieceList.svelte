<script lang="ts">
import { Archive, FileMusic } from '@lucide/svelte';
import { tick, untrack } from 'svelte';
import { apiFetch } from '#lib/api.ts';
import EmptyState from '#lib/components/EmptyState.svelte';
import InfiniteList from '#lib/components/InfiniteList.svelte';
import PlayLink from '#lib/components/PlayLink.svelte';
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { pieceListSource, piecesWithInactive } from '#lib/list-sources.ts';
import { neighborHref, READ_PARAM } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { pieceSearch } from '#lib/stores/pieceSearch.svelte.ts';
import { morphToDetail } from '#lib/view-transition.ts';

interface PieceItem {
    id: string;
    title: string;
    composer: string | null;
    part_count: number;
    is_active: boolean;
    fanfare_name?: string;
    fanfare_slug?: string;
    fanfare_logo?: string | null;
}

interface Props {
    fanfareSlug: string;
    compact?: boolean;
    currentPieceId?: string;
    /** The open piece is inactive: the list shows inactive pieces so it is there. */
    currentPieceInactive?: boolean;
    /** Aggregated "all bands" mode: fetch /api/auth/pieces and show the fanfare
     *  name, linking each item to its own band. */
    aggregated?: boolean;
    /** The live list, not a swipe preview: it starts the search afresh. A
     *  preview must not wipe the search of the list it stands for. */
    ownsSearch?: boolean;
}

const {
    fanfareSlug,
    compact = false,
    currentPieceId,
    currentPieceInactive = false,
    aggregated = false,
    ownsSearch = true,
}: Props = $props();

// The search and the toggle live in the header (pieceSearch). Both start
// afresh on each visit: the list is about what the band plays now. Unless the
// open piece is inactive: it must be in the list beside it.
// svelte-ignore state_referenced_locally
if (ownsSearch) pieceSearch.reset(currentPieceInactive);
$effect(() => {
    if (ownsSearch && currentPieceInactive) pieceSearch.showInactive = true;
});
let complete = $state(false);
let count = $state(0);
/** Whether the band has inactive pieces, asked only when no active one shows. */
let hasInactive = $state(false);

const searchQuery = $derived(pieceSearch.query);
const withInactive = $derived(piecesWithInactive(pieceSearch));

// A band switch, a new (debounced) search term or the toggle is a new query
// key (cold, skeleton); a mutation invalidating ['pieces'] refetches in place.
const scope = $derived(aggregated ? 'all' : fanfareSlug);

// Another band's list starts afresh too.
// svelte-ignore state_referenced_locally
let searchedScope = scope;
$effect(() => {
    if (scope === searchedScope) return;
    searchedScope = scope;
    if (ownsSearch) untrack(() => pieceSearch.reset(currentPieceInactive));
});
const base = $derived(
    aggregated ? '/api/auth/pieces' : `/api/fanfare/${fanfareSlug}/pieces`,
);

const source = $derived(
    pieceListSource<PieceItem>(scope, searchQuery, withInactive),
);

// No active piece: an empty list must not claim the library is empty when it
// only holds inactive pieces.
$effect(() => {
    if (withInactive || !complete || count > 0) return;
    void apiFetch(`${base}?limit=1`)
        .then(async (response) => {
            if (!response.ok) return;
            hasInactive = (await response.json()).items.length > 0;
        })
        .catch(() => {});
});

/** The URL of a piece. With `read`, the piece opens in the full-screen
 *  reader. */
function pieceHref(p: PieceItem, read = false): string {
    return neighborHref('partitions', p.id, {
        isAll: aggregated,
        slug: aggregated ? (p.fanfare_slug ?? '') : fanfareSlug,
        params: read ? new URLSearchParams({ [READ_PARAM]: '1' }) : undefined,
    });
}

async function scrollToCurrent() {
    if (!compact || !currentPieceId) return;
    await tick();
    document
        .getElementById(`piece-list-${currentPieceId}`)
        ?.scrollIntoView({ block: 'center' });
}
</script>

<div class="space-y-3">
	<InfiniteList
		queryKey={source.queryKey}
		queryFn={source.queryFn}
		onLoaded={scrollToCurrent}
		bind:complete
		bind:count
	>
		{#snippet list(pieces)}
			<ul class="{compact ? 'space-y-0.5' : 'space-y-2'}" role="list">
				{#each pieces as p (p.id)}
					<li id="piece-list-{p.id}" class="relative">
						<a
							href={pieceHref(p)}
							aria-current={currentPieceId === p.id ? 'page' : undefined}
							use:morphToDetail
							class="block rounded-lg px-3 py-2.5 border-2 relative row-press transition-colors {p.part_count > 0 ? 'pr-14' : ''} {currentPieceId === p.id ? 'bg-primary-500/10 border-primary-500/30' : 'border-transparent hover:bg-surface-100-900'}"
						>
							<span class="flex items-center gap-1.5 text-sm min-w-0">
								<span class="font-medium line-clamp-1 {p.is_active ? '' : 'text-surface-500'}">{p.title}</span>
								{#if !p.is_active}
									<Archive size={13} class="shrink-0 text-surface-400" aria-hidden="true" />
									<span class="sr-only">{m.partitions_inactiveBadge()}</span>
								{/if}
								{#if aggregated}<span class="text-surface-400 line-clamp-1">{`· ${p.fanfare_name}`}</span>{/if}
							</span>
							{#if p.composer}
								<span class="block text-xs text-surface-400 line-clamp-1">{p.composer}</span>
							{/if}
						</a>
						<!-- A piece with no part has nothing to read. -->
						{#if p.part_count > 0}
							<PlayLink href={pieceHref(p, true)} name={p.title} />
						{/if}
					</li>
				{/each}
			</ul>
		{/snippet}
		{#snippet empty()}
			{#if searchQuery}
				<!-- A search with no result says so, without the empty state. -->
				<p class="text-surface-600-400 text-sm py-4 text-center">
					{m.common_noResults()}
				</p>
			{:else if !withInactive && hasInactive}
				<EmptyState icon={FileMusic} message={m.partitions_allInactive()}>
					<button type="button" class="btn btn-sm preset-tonal" onclick={() => (pieceSearch.showInactive = true)}>
						{m.partitions_showInactive()}
					</button>
				</EmptyState>
			{:else}
				<EmptyState icon={FileMusic} message={m.partitions_noPieces()} />
			{/if}
		{/snippet}
		<!-- Rows with the markup of the pieces, so they are as tall: the title,
		     the composer, and the play button. -->
		{#snippet skeleton()}
			<SkeletonRows count={8} class={compact ? 'space-y-0.5' : 'space-y-2'} rowClass="relative">
				{#snippet row()}
					<span class="block rounded-lg px-3 py-2.5 pr-14 border-2 border-transparent">
						<span class="block text-sm font-medium"><TextBar length={16} /></span>
						<span class="block text-xs"><TextBar length={12} /></span>
					</span>
					<span class="absolute right-1.5 top-1/2 -translate-y-1/2 size-10 rounded-full bg-surface-200-800"></span>
				{/snippet}
			</SkeletonRows>
		{/snippet}
	</InfiniteList>
</div>
