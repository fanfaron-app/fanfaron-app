<script lang="ts">
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** What is loading, for screen readers. */
    label?: string;
}

let { label = m.common_loading() }: Props = $props();
</script>

<!-- A Material indeterminate linear progress indicator, on the edge of what
     loads. It shows after 200 ms only, so a quick answer shows nothing. -->
<div role="progressbar" aria-label={label} class="skeleton-delayed relative h-1 overflow-hidden rounded-full bg-primary-500/20">
	<div class="bar absolute inset-y-0 left-0 w-2/5 rounded-full bg-primary-500"></div>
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
