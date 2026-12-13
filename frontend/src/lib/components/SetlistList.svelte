<script lang="ts">
import { Archive, ListMusic } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import EmptyState from '#lib/components/EmptyState.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PlayLink from '#lib/components/PlayLink.svelte';
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { setlistLength, tunesLine } from '#lib/duration.ts';
import { revealWhenLoaded } from '#lib/load-reveal.svelte.ts';
import { setlistHref } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { type SetlistSummary, setlistsOptions } from '#lib/queries/setlists.ts';
import { foldText } from '#lib/search.ts';
import { setlistSearch } from '#lib/stores/setlistSearch.svelte.ts';
import { morphToDetail } from '#lib/view-transition.ts';

interface Props {
    fanfareSlug: string;
    currentSetlistId?: string;
    aggregated?: boolean;
}

const { fanfareSlug, currentSetlistId, aggregated = false }: Props = $props();

// A band switch is a new query key (cold, skeleton); a setlist mutation
// invalidating ['setlists'] refetches in place, keeping the current list on
// screen until fresh data arrives, so the master never flashes a skeleton.
const scope = $derived(aggregated ? 'all' : fanfareSlug);
const query = createQuery(() => setlistsOptions(scope));
const allSetlists = $derived(query.data ?? []);

// The list is held in full, so the search filters it here.
const searched = $derived(foldText(setlistSearch.query));

// The archives show only the archived setlists, and the list the others:
// the partitions layout turns the toggle off on each visit. Out of the
// archives, a search looks through the archived ones too, so a setlist the
// band no longer plays is never taken for deleted. A row cached before the
// field existed counts as active.
const archives = $derived(setlistSearch.showArchived);
const setlists = $derived(
    allSetlists.filter((s) => {
        const archived = s.is_active === false;
        if (archives && !archived) return false;
        if (searched) return foldText(s.name).includes(searched);
        return archives || !archived;
    }),
);

let box = $state<HTMLDivElement>();
revealWhenLoaded(
    () => box,
    () => query.isPending,
);

/** Where a setlist row opens, or with `read` what its play button reads. */
function rowHref(s: SetlistSummary, read = false): string {
    return setlistHref({
        isAll: aggregated,
        slug: aggregated ? (s.fanfare_slug ?? '') : fanfareSlug,
        setlistId: s.id,
        read,
    });
}
</script>

<div bind:this={box} class="space-y-3">
	{#if archives}
		<!-- The header's toggle alone says little on a phone. -->
		<h2 class="flex items-center gap-2 px-3 text-sm font-medium text-surface-700-300">
			<Archive size={16} aria-hidden="true" />
			{m.setlists_archives()}
		</h2>
	{/if}
	{#if query.isPending}
		<!-- Rows with the markup of the setlists, so they are as tall: the
		     name, the count of tunes, and the play button. -->
		<SkeletonRows count={8} class="space-y-0.5" rowClass="relative">
			{#snippet row()}
				<span class="block rounded-lg px-3 py-2.5 pr-14 border-2 border-transparent">
					<span class="block text-sm font-medium"><TextBar length={14} /></span>
					<span class="block text-xs"><TextBar length={9} /></span>
				</span>
				<span class="absolute right-1.5 top-1/2 -translate-y-1/2 size-10 rounded-full bg-surface-200-800"></span>
			{/snippet}
		</SkeletonRows>
	{:else if query.isError && allSetlists.length === 0}
		<LoadFailure retry={() => query.refetch()} compact />
	{:else if allSetlists.length === 0}
		<EmptyState icon={ListMusic} message={m.setlists_empty()} />
	{:else if setlists.length === 0 && searched}
		<!-- A search with no result says so, without the empty state. -->
		<p class="text-surface-600-400 text-sm py-4 text-center">{m.common_noResults()}</p>
	{:else if setlists.length === 0 && archives}
		<EmptyState icon={Archive} message={m.setlists_noArchives()} />
	{:else if setlists.length === 0}
		<EmptyState icon={ListMusic} message={m.setlists_allArchived()}>
			<button type="button" class="btn btn-sm preset-tonal" onclick={() => (setlistSearch.showArchived = true)}>
				{m.setlists_showArchives()}
			</button>
		</EmptyState>
	{:else}
		<ul class="space-y-0.5" role="list">
			{#each setlists as s (s.id)}
				<li class="relative">
					<a
						href={rowHref(s)}
						aria-current={currentSetlistId === s.id ? 'page' : undefined}
						use:morphToDetail
						class="block rounded-lg px-3 py-2.5 border-2 relative row-press transition-colors {s.tune_count > 0 ? 'pr-14' : ''} {currentSetlistId === s.id ? 'bg-primary-500/10 border-primary-500/30' : 'border-transparent hover:bg-surface-100-900'}"
					>
						<span class="flex items-center gap-1.5 text-sm"><span class="min-w-0 line-clamp-1"><span class="font-medium {s.is_active === false && !archives ? 'text-surface-500' : ''}">{s.name}</span>{#if aggregated && s.fanfare_name}<span class="text-surface-400 font-normal">{` · ${s.fanfare_name}`}</span>{/if}</span>{#if s.is_active === false && !archives}<Archive size={13} class="shrink-0 text-surface-400" aria-hidden="true" /><span class="sr-only">{m.setlists_archivedBadge()}</span>{/if}</span>
						<span class="block text-xs text-surface-400 line-clamp-1">{tunesLine(s.tune_count, setlistLength(s))}</span>
					</a>
					{#if s.tune_count > 0}
						<PlayLink href={rowHref(s, true)} name={s.name} />
					{/if}
				</li>
			{/each}
		</ul>
	{/if}
</div>
