<script lang="ts">
import { ArrowDown, ArrowUp } from '@lucide/svelte';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** Whether the button shows. Hidden, it stays in place, faded out, so
     *  it can grow in, and the keyboard can still reach it. */
    shown: boolean;
    /** Where today is from the rows on screen. */
    direction: 'up' | 'down';
    onclick: () => void;
    /** In a box that scrolls both ways, such as the table, rather than the
     *  page: it keeps to the width of the box. The box ends on the nav bar,
     *  so the button still lines up on the FAB. */
    inBox?: boolean;
}

const { shown, direction, onclick, inBox = false }: Props = $props();
</script>

<!-- Floats at the bottom of the agenda while today is off screen, with its
     middle on the middle of the FAB. It takes no room in the list: the box is
     as tall as the button and pulled up by as much. Nothing hangs below it,
     so the list does not scroll further than its own end. -->
<div
	class="today-chip pointer-events-none sticky z-30 flex justify-center {inBox ? 'left-0 w-[100cqw]' : ''}"
	data-shown={shown || undefined}
	data-in-box={inBox || undefined}
>
	<button
		type="button"
		class="btn pointer-events-auto rounded-full shadow-lg preset-filled-primary-500"
		{onclick}
	>
		{#if direction === 'up'}
			<ArrowUp size={16} aria-hidden="true" />
		{:else}
			<ArrowDown size={16} aria-hidden="true" />
		{/if}
		{m.events_today()}
	</button>
</div>

<style>
	/* As a FAB in MD3: it grows in and fades in, and leaves faster than it
	   came. A change of mind halfway turns back from where it is. Hidden, it
	   only fades out: a tap goes through it, but the keyboard and a screen
	   reader still reach it, and it shows when the keyboard gives it the
	   focus. A click leaves the focus on it: that does not count.
	   The box takes the height of the button, which is the least height of
	   a `.btn` unless large text makes it taller. */
	.today-chip {
		margin-top: calc(-1 * var(--btn-min-height));
		bottom: calc(var(--fab-line) - var(--btn-min-height) / 2);
		opacity: 0;
		scale: 0.8;
		transition-property: opacity, scale;
		transition-duration: 150ms;
		transition-timing-function: var(--md-emphasized-accelerate);
	}

	/* The box ends on the nav bar: the button still lines up on the FAB. */
	.today-chip[data-in-box] {
		bottom: calc(var(--fab-line) - var(--nav-bar-height, 0px) - var(--btn-min-height) / 2);
	}

	.today-chip:not([data-shown]):not(:has(:focus-visible)) button {
		pointer-events: none;
	}

	.today-chip[data-shown],
	.today-chip:has(:focus-visible) {
		opacity: 1;
		scale: 1;
		transition-duration: 200ms;
		transition-timing-function: var(--md-emphasized-decelerate);
	}

	/* Less motion: it only fades. */
	@media (prefers-reduced-motion: reduce) {
		.today-chip {
			scale: 1;
		}
	}
</style>
