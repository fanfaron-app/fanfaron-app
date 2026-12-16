<script lang="ts">
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** What is loading, for screen readers. */
    label?: string;
    /** How much is done, from 0 to 1. Without it, the bar is indeterminate. */
    value?: number;
}

let { label = m.common_loading(), value }: Props = $props();

const percent = $derived(
    value === undefined
        ? undefined
        : Math.round(Math.min(1, Math.max(0, value)) * 100),
);
</script>

<!-- A Material linear progress indicator, on the edge of what loads. It shows
     after 200 ms only, so a quick answer shows nothing. -->
<div
	role="progressbar"
	aria-label={label}
	aria-valuemin={percent === undefined ? undefined : 0}
	aria-valuemax={percent === undefined ? undefined : 100}
	aria-valuenow={percent}
	class="skeleton-delayed relative h-1 overflow-hidden rounded-full bg-primary-500/20"
>
	{#if percent === undefined}
		<div class="bar absolute inset-y-0 left-0 w-2/5 rounded-full bg-primary-500"></div>
	{:else}
		<div class="absolute inset-y-0 left-0 rounded-full bg-primary-500 transition-[width] duration-200 ease-out" style:width="{percent}%"></div>
	{/if}
</div>

<style>
	.bar {
		animation: slide 1.4s ease-in-out infinite;
	}

	@keyframes slide {
		from {
			transform: translateX(-100%);
		}
		to {
			transform: translateX(250%);
		}
	}

	@media (prefers-reduced-motion: reduce) {
		.bar {
			animation-duration: 3s;
		}
	}
</style>
