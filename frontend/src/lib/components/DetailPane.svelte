<script lang="ts">
import type { Snippet } from 'svelte';

interface Props {
    children: Snippet;
}

const { children }: Props = $props();
</script>

<!-- `relative`, like every scrolling pane: an absolutely positioned child
     (an `sr-only` label, a badge) is placed against its nearest positioned
     ancestor. Without one here, it sits outside the pane's scroll and the
     whole page grows past the screen. -->
<!-- The bottom gap is a variable so that what sticks to the bottom of the pane
     can reach past it: a sticky element stops at its scroll container's
     padding. -->
<div class="relative expanded:flex-1 expanded:overflow-y-auto expanded:px-6 expanded:pt-4 [--pane-bottom-gap:1.5rem] expanded:pb-[var(--pane-bottom-gap)]">
	<div class="p-4 expanded:p-0 expanded:mx-auto expanded:max-w-3xl expanded:min-h-full">
		{@render children()}
	</div>
</div>
