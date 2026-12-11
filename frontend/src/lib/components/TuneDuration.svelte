<script lang="ts">
import { formatDuration } from '#lib/duration.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** How long the tune lasts, in seconds. */
    seconds: number | null | undefined;
    /** Whether some tune of the setlist has a duration. */
    timed: boolean;
}

const { seconds, timed }: Props = $props();
</script>

<!-- At the end of a tune's row in a setlist. A tune with no duration shows a
     dash, so the total that leaves it out can be traced back to it; when no
     tune has one, nothing shows. -->
{#if seconds}
	<span class="shrink-0 text-xs tabular-nums text-surface-600-400">{formatDuration(seconds)}</span>
{:else if timed}
	<span class="shrink-0 text-xs tabular-nums text-surface-600-400"><span aria-hidden="true">–:––</span><span class="sr-only">{m.setlists_noDuration()}</span></span>
{/if}
