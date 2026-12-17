<script module lang="ts">
/** How long an action waits before it says it is under way. An answer within
 *  this time reads as instant, as for the skeletons in app.css. */
export const PENDING_DELAY_MS = 200;
</script>

<script lang="ts">
import { LoaderCircle } from '@lucide/svelte';
import type { Snippet } from 'svelte';

// An icon or a label that turns into a spinner while its action waits on the
// network. The spinner shows only once the wait is long enough to notice, so a
// quick answer does not flash it. The spinner sits over what it replaces, so
// nothing moves, and screen readers still read the label.

interface Props {
    /** Whether the action is under way. */
    pending: boolean;
    /** The spinner's size in pixels: give the icon's. */
    size?: number;
    /** The icon or label shown the rest of the time. */
    children: Snippet;
}

let { pending, size = 18, children }: Props = $props();
</script>

<span class="inline-grid place-items-center">
	<span class="idle col-start-1 row-start-1 inline-flex" class:pending>{@render children()}</span>
	{#if pending}
		<span aria-hidden="true" class="spinner col-start-1 row-start-1 inline-flex"><LoaderCircle {size} class="animate-spin" /></span>
	{/if}
</span>

<style>
	/* The delay is PENDING_DELAY_MS: change both together. */
	.idle.pending {
		animation: pending-fade 150ms ease-out 200ms both reverse;
	}

	.spinner {
		animation: pending-fade 150ms ease-out 200ms both;
	}

	@keyframes pending-fade {
		from {
			opacity: 0;
		}

		to {
			opacity: 1;
		}
	}
</style>
