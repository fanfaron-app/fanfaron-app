<script lang="ts">
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';

interface Props {
    /** How many tunes the list of setlists counted, when it had the setlist. */
    count?: number | undefined;
}

const { count }: Props = $props();

// A long setlist fills the screen well before its last rows.
const rows = $derived(Math.min(count ?? 5, 8));
</script>

<!-- The tunes while they load, in rows shaped like theirs. On a large screen
     the list beside the page shows them, as it does for the loaded page. -->
{#snippet row()}
	<span class="flex items-center gap-2 pl-3 pr-14 py-2.5 border-2 border-transparent">
		<span class="size-6 shrink-0 rounded-md bg-surface-200-800"></span>
		<span class="min-w-0 flex-1">
			<span class="block font-medium text-sm"><TextBar length={18} /></span>
			<span class="block text-xs"><TextBar length={10} /></span>
		</span>
	</span>
{/snippet}

<section class="expanded:hidden" aria-busy="true">
	<SkeletonRows count={rows} class="space-y-0.5" {row} />
</section>
