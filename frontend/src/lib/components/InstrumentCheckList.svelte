<script lang="ts">
import type { Snippet } from 'svelte';

interface Props {
    /** The `InstrumentCheckRow`s. */
    children: Snippet;
}

const { children }: Props = $props();
</script>

<!-- One column, or two when the pane is wide enough. The negative margin lines
     the row content up with the text above, since each row has its own
     padding for its tint. -->
<div
	class="-mx-3 grid grid-cols-[repeat(auto-fill,minmax(min(18rem,100%),1fr))] gap-x-4 gap-y-1"
>
	{@render children()}
</div>
