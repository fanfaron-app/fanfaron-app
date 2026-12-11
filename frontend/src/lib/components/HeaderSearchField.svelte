<script lang="ts">
import { ArrowLeft, X } from '@lucide/svelte';
import { onBackButton } from '#lib/capacitor-app.ts';
import Tooltip from '#lib/components/Tooltip.svelte';
import * as m from '#lib/paraglide/messages.js';
import type { HeaderSearch } from '#lib/stores/headerActions.ts';

interface Props {
    search: HeaderSearch;
}

const { search }: Props = $props();

let field: HTMLInputElement | undefined = $state();

// The field takes the focus as it opens, so the keyboard comes up with it.
$effect(() => {
    field?.focus();
});

// The Android back button closes the search, as the back arrow does.
$effect(() =>
    onBackButton(() => {
        search.stop();
        return true;
    }),
);

/** Empty the field and keep typing. */
function clear() {
    search.input('');
    field?.focus();
}

/** Escape closes the search, as the back arrow does. */
function onkeydown(event: KeyboardEvent) {
    if (event.key !== 'Escape' || event.defaultPrevented) return;
    event.preventDefault();
    search.stop();
}
</script>

<!-- The top app bar as a search field (MD3 search view): the way out first,
     then the field, then a way to empty it. -->
<div class="flex flex-1 items-center gap-1 min-w-0">
	<Tooltip label={m.common_closeSearch()}>
		{#snippet trigger(attrs)}
			<button
				{...attrs}
				type="button"
				onclick={() => search.stop()}
				aria-label={m.common_closeSearch()}
				class="shrink-0 -ml-2 p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors press-instant"
			>
				<ArrowLeft size={24} />
			</button>
		{/snippet}
	</Tooltip>
	<input
		bind:this={field}
		type="search"
		value={search.text}
		oninput={(e) => search.input(e.currentTarget.value)}
		{onkeydown}
		placeholder={search.placeholder}
		aria-label={search.label}
		class="header-search flex-1 min-w-0 bg-transparent text-base focus:outline-none"
	/>
	{#if search.text}
		<Tooltip label={m.common_clearSearch()}>
			{#snippet trigger(attrs)}
				<button
					{...attrs}
					type="button"
					onclick={clear}
					aria-label={m.common_clearSearch()}
					class="shrink-0 p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors press-instant"
				>
					<X size={24} />
				</button>
			{/snippet}
		</Tooltip>
	{/if}
</div>

<style>
    /* The field has its own clear button, so the browser's is hidden. */
    .header-search::-webkit-search-cancel-button {
        appearance: none;
    }
</style>
