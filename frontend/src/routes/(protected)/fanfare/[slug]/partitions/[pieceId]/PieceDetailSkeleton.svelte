<script lang="ts">
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';

interface Props {
    /** How many parts the library counted, when its row was cached. */
    parts?: number | undefined;
}

const { parts }: Props = $props();

// A long list of parts fills the screen well before its last rows.
const rows = $derived(Math.min(parts ?? 3, 6));
</script>

<!-- The piece page while it loads: its list of parts, in rows shaped like
     theirs, each with the outline of its sheet. -->
{#snippet row()}
	<span class="flex items-center gap-3 px-1 py-2">
		<span class="w-12 shrink-0 aspect-[1/1.414] rounded bg-surface-200-800"></span>
		<span class="min-w-0 flex-1">
			<span class="block text-sm font-medium"><TextBar length={16} /></span>
			<span class="block text-xs"><TextBar length={10} /></span>
		</span>
	</span>
{/snippet}

<section class="space-y-5" aria-busy="true">
	{#if rows > 0}
		<div>
			<!-- The heading of the parts. -->
			<div class="text-xs font-semibold mb-1 skeleton-delayed" aria-hidden="true">
				<span class="animate-pulse motion-reduce:animate-none"><TextBar length={8} /></span>
			</div>
			<SkeletonRows count={rows} class="divide-y divide-surface-200-800" {row} />
		</div>
	{/if}
</section>
