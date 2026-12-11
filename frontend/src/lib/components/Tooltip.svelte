<script lang="ts">
import { Tooltip, useTooltip } from '@skeletonlabs/skeleton-svelte';
import type { Snippet } from 'svelte';
import { coarsePointer } from '#lib/stores/device.ts';

interface Props {
    /** Text shown in the tooltip; also the trigger's accessible name upstream. */
    label: string;
    /** Renders the interactive element, spreading the Zag trigger attributes onto it. */
    trigger: Snippet<[Record<string, unknown>]>;
    placement?: 'top' | 'bottom' | 'left' | 'right';
}

let { label, trigger, placement = 'bottom' }: Props = $props();

const uid = $props.id();
const tooltip = useTooltip(() => ({
    id: uid,
    openDelay: 500,
    closeDelay: 100,
    positioning: { placement, gutter: 4 },
}));
</script>

<!--
	Desktop-only hover/focus tooltip for icon-only buttons (MD3). On coarse
	pointers (touch) it degrades to the bare trigger: taps focus the element and
	would otherwise flash the tooltip, and there is no hover to reveal it anyway.
-->
{#if $coarsePointer}
	{@render trigger({})}
{:else}
	<Tooltip.Provider value={tooltip}>
		<Tooltip.Trigger>
			{#snippet element(attributes)}
				{@render trigger(attributes)}
			{/snippet}
		</Tooltip.Trigger>
		<Tooltip.Positioner>
			<Tooltip.Content
				class="bg-surface-950-50 text-surface-50-950 text-xs font-medium rounded px-2 py-1 shadow-lg select-none z-50"
			>
				{label}
			</Tooltip.Content>
		</Tooltip.Positioner>
	</Tooltip.Provider>
{/if}
