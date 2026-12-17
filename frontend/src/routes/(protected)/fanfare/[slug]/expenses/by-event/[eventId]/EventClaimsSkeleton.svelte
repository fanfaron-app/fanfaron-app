<script lang="ts">
import TextBar from '#lib/components/TextBar.svelte';

interface Props {
    /** How many claims the directory counted, when its row was cached. */
    claims?: number | undefined;
}

const { claims }: Props = $props();

// A long run of claims fills the screen well before its last rows.
const rows = $derived(Math.min(claims ?? 3, 8));

const PULSE = 'animate-pulse motion-reduce:animate-none';
</script>

<!-- The claims of an event while they load: a card of rows shaped like
     theirs, the claim on the left and its amounts on the right. -->
<section class="skeleton-delayed" aria-busy="true">
	{#if rows > 0}
		<div class="space-y-2" aria-hidden="true">
			<p class="text-xs {PULSE}"><TextBar length={10} /></p>
			<ul class="card preset-outlined-surface-200-800 p-3 divide-y divide-surface-200-800">
				{#each { length: rows } as _}
					<li class="flex items-center justify-between gap-4 py-1.5 {PULSE}">
						<span class="min-w-0">
							<span class="block text-sm"><TextBar length={14} /></span>
							<span class="block text-xs"><TextBar length={10} /></span>
						</span>
						<span class="text-sm"><TextBar length={12} /></span>
					</li>
				{/each}
			</ul>
		</div>
	{/if}
</section>
