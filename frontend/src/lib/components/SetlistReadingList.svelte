<script lang="ts">
import { createQuery } from '@tanstack/svelte-query';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PlayLink from '#lib/components/PlayLink.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import TuneDuration from '#lib/components/TuneDuration.svelte';
import { setlistTuneHref } from '#lib/nav.ts';
import { setlistOptions } from '#lib/queries/setlists.ts';
import { morphToDetail } from '#lib/view-transition.ts';

interface Props {
    fanfareSlug: string;
    setlistId: string;
    currentPos?: number;
    aggregated?: boolean;
}

const {
    fanfareSlug,
    setlistId,
    currentPos,
    aggregated = false,
}: Props = $props();

/** Where a tune row opens: its piece, or full-screen with `read`. In "all"
 *  scope the band comes from ?f while navigation stays under /all. */
function tuneHref(pieceId: string, position: number, read = false): string {
    return setlistTuneHref({
        isAll: aggregated,
        slug: fanfareSlug,
        pieceId,
        setlistId,
        position,
        read,
    });
}

// Same key and payload shape as the setlist detail loaders (fanfareSlug is the
// real band in both scopes), so this shares their cache entry: switching setlist
// is a new key (skeleton), while an edit invalidating ['setlist'] refetches in
// place and the master updates without flashing a skeleton.
const query = createQuery(() => ({
    ...setlistOptions(fanfareSlug, setlistId),
    enabled: !!setlistId,
}));
const items = $derived(query.data?.items ?? []);
const timed = $derived(items.some((item) => item.duration_seconds));
</script>

{#if query.isPending && !!setlistId}
	<SkeletonList count={5} lines={1} />
{:else if query.isError}
	<LoadFailure retry={() => query.refetch()} compact />
{:else}
	<ol class="space-y-0.5">
		{#each items as item (item.id)}
			<li class="relative">
				<a
					href={tuneHref(item.piece_id, item.position)}
					aria-current={currentPos === item.position ? 'page' : undefined}
					use:morphToDetail
					class="flex items-center gap-2 rounded-lg pl-3 pr-14 py-2.5 border-2 relative row-press transition-colors {currentPos === item.position ? 'bg-primary-500/10 border-primary-500/30' : 'border-transparent hover:bg-surface-100-900'}"
				>
					<span class="size-6 shrink-0 rounded-md bg-surface-200-800 text-surface-500 text-xs font-bold flex items-center justify-center tabular-nums">{item.position + 1}</span>
					<span class="min-w-0 flex-1">
						<span class="block font-medium text-sm line-clamp-1">{item.title}</span>
						{#if item.composer}
							<span class="block text-xs text-surface-400 line-clamp-1">{item.composer}</span>
						{/if}
					</span>
					<TuneDuration seconds={item.duration_seconds} {timed} />
				</a>
				<PlayLink href={tuneHref(item.piece_id, item.position, true)} name={item.title} />
			</li>
		{/each}
	</ol>
{/if}
