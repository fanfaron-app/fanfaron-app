<script lang="ts">
import InstrumentDisc from '#lib/components/InstrumentDisc.svelte';
import { instrumentKindLabel } from '#lib/instruments.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    kind: string;
    /** The instrument to point out, said in words beside its name: the
     *  reader's own, or a musician's usual one. */
    mine?: boolean;
    /** What the pointed-out instrument is called; "My instrument" by default. */
    mineLabel?: string;
    /** A download under way for this instrument, from 0 to 1: drawn as a ring
     *  around the disc. Null or absent when nothing is downloading. */
    progress?: number | null;
}

const {
    kind,
    mine = false,
    mineLabel = m.instruments_mine(),
    progress = null,
}: Props = $props();

// On a 100-long path, so the dash length is the percentage.
const filled = $derived(progress === null ? 0 : Math.round(progress * 100));
</script>

<!-- The content of one row in a list of instruments: the disc, then the name.
     The download ring is drawn just outside the disc, in the row's gap, and
     takes no layout space: the row does not move when it appears. It is
     decorative: the page states the overall progress in words. -->
<span class="flex min-w-0 items-center gap-3">
	<span class="relative shrink-0">
		<InstrumentDisc {kind} />
		{#if progress !== null}
			<svg class="absolute -inset-1 -rotate-90" viewBox="0 0 36 36" aria-hidden="true">
				<circle cx="18" cy="18" r="16.5" fill="none" stroke-width="3" class="stroke-primary-500/20" />
				<circle
					cx="18"
					cy="18"
					r="16.5"
					fill="none"
					stroke-width="3"
					stroke-linecap={filled === 0 ? 'butt' : 'round'}
					pathLength="100"
					stroke-dasharray="{filled} 100"
					class="stroke-primary-700-300 transition-[stroke-dasharray] duration-300"
				/>
			</svg>
		{/if}
	</span>
	<!-- On the same line as the name, so every row of a list keeps one height. -->
	<span class="truncate text-sm">
		{instrumentKindLabel(kind)}
		{#if mine}
			<span class="text-xs text-surface-600-400">· {mineLabel}</span>
		{/if}
	</span>
</span>
