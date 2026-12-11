<script lang="ts">
import { ZoomIn, ZoomOut } from '@lucide/svelte';
import * as m from '#lib/paraglide/messages.js';
import { type SheetZoom, zoomLabel } from '#lib/sheet-zoom.svelte.ts';

interface Props {
    zoom: SheetZoom;
    /** The colours of the buttons, for the bar they sit in. */
    tint?: string;
}

const { zoom, tint = 'text-surface-500 hover:bg-surface-100-900' }: Props =
    $props();
</script>

<!-- Zoom. The buttons from `expanded` up; on a touch screen, a pinch or a
     double tap does it, and the level shows only while zoomed. The level is
     the way back to the width of the screen. -->
<div class="flex shrink-0 items-center">
	<button
		type="button"
		onclick={() => zoom.step(-1)}
		disabled={!zoom.zoomed}
		aria-label={m.partitions_zoomOut()}
		class="hidden expanded:inline-flex shrink-0 rounded p-2.5 pointer-coarse:p-3 transition-colors disabled:pointer-events-none disabled:opacity-30 {tint}"
	>
		<ZoomOut size={20} />
	</button>
	<button
		type="button"
		onclick={() => zoom.reset()}
		disabled={!zoom.zoomed}
		class="{zoom.zoomed ? 'inline-flex' : 'hidden expanded:inline-flex'} shrink-0 items-center justify-center min-w-14 rounded px-2 py-1 min-h-10 pointer-coarse:min-h-11 text-sm tabular-nums transition-colors disabled:pointer-events-none disabled:opacity-60 {tint}"
	>
		{zoomLabel(zoom.level)}
		<!-- Added to the level rather than an aria-label, which would replace
		     it (WCAG 2.5.3). -->
		<span class="sr-only">{m.partitions_zoomReset()}</span>
	</button>
	<button
		type="button"
		onclick={() => zoom.step(1)}
		disabled={zoom.atMax}
		aria-label={m.partitions_zoomIn()}
		class="hidden expanded:inline-flex shrink-0 rounded p-2.5 pointer-coarse:p-3 transition-colors disabled:pointer-events-none disabled:opacity-30 {tint}"
	>
		<ZoomIn size={20} />
	</button>
</div>
<p class="sr-only" role="status">{zoom.announcement}</p>
