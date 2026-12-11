<script lang="ts">
import { Music } from '@lucide/svelte';
import { INSTRUMENT_ICONS } from '#lib/instrument-icons.ts';
import type { InstrumentKind } from '#lib/instruments.ts';

interface Props {
    /** Instrument kind, or null for musicians who play nothing listed. */
    kind: string | null;
    /** Width and height in pixels. */
    size?: number;
    class?: string;
}

const { kind, size = 18, class: klass }: Props = $props();

const drawing = $derived(
    kind ? (INSTRUMENT_ICONS[kind as InstrumentKind] ?? null) : null,
);
</script>

<!-- Decorative: whatever shows the icon also names the instrument. -->
{#if drawing}
	<svg
		xmlns="http://www.w3.org/2000/svg"
		width={size}
		height={size}
		viewBox="0 0 24 24"
		fill="none"
		stroke="currentColor"
		stroke-width="2"
		stroke-linecap="round"
		stroke-linejoin="round"
		class={klass}
		aria-hidden="true"
	>
		<!-- A constant from the code, never user input. -->
		{@html drawing}
	</svg>
{:else}
	<Music {size} class={klass} aria-hidden="true" />
{/if}
