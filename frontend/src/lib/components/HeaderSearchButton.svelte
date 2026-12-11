<script lang="ts">
import { Search } from '@lucide/svelte';
import { flushSync } from 'svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import type { HeaderSearch } from '#lib/stores/headerActions.ts';

interface Props {
    search: HeaderSearch;
}

const { search }: Props = $props();

let button: HTMLButtonElement | undefined = $state();

/** Open the field and focus it before the tap is over: iOS only raises the
 *  keyboard for a focus given during the user's gesture. */
function open() {
    flushSync(() => search.start());
}

// The field was just closed while it had the focus: the magnifier takes it
// back, rather than leaving it on the page body. A header hidden at this
// width does not claim it.
$effect(() => {
    if (button?.offsetParent && search.takeFocusBack()) button.focus();
});
</script>

<!-- The magnifier of a top app bar: it opens the search in place of the
     title. It only reads, so it stays usable offline. -->
<Tooltip label={search.label}>
	{#snippet trigger(attrs)}
		<button
			{...attrs}
			bind:this={button}
			type="button"
			onclick={open}
			aria-label={search.label}
			class="flex p-3 rounded transition-colors press-instant hover:bg-surface-200-800 active:bg-surface-300-700"
		>
			<Search size={24} />
		</button>
	{/snippet}
</Tooltip>
