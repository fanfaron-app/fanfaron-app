<script lang="ts">
import { ChevronDown } from '@lucide/svelte';
import type { RingArc } from '#lib/event-groups.ts';

interface Props {
    /** One arc per event, in the order of their dates. */
    arcs: RingArc[];
    /** The group shows its events: the chevron points up. */
    open: boolean;
}

const { arcs, open }: Props = $props();

/** The diameter in px, as the `size-12` of the ring, and the width of its
 *  line: those of the agenda's answer discs, whose border it matches. */
const size = 48;
const STROKE = 2;
const radius = size / 2 - STROKE / 2;
const centre = size / 2;

/** The colour of an arc: the answer's, the colour of actions for an answer
 *  to give, grey for one that can no longer be given. */
const TONE: Record<RingArc, string> = {
    PRESENT: 'text-success-500',
    MAYBE: 'text-warning-500',
    ABSENT: 'text-error-500',
    ask: 'text-primary-700-300',
    empty: 'text-surface-400-600',
};

/** A point of the circle, `degrees` clockwise from the top. */
function point(degrees: number): string {
    const angle = ((degrees - 90) * Math.PI) / 180;
    return `${(centre + radius * Math.cos(angle)).toFixed(2)} ${(centre + radius * Math.sin(angle)).toFixed(2)}`;
}

// A gap between arcs that shrinks with their number, so many arcs still show.
const paths = $derived.by(() => {
    const count = arcs.length;
    const share = 360 / count;
    const gap = count > 1 ? Math.min(12, share / 3) : 0;
    return arcs.map((arc, index) => {
        const from = index * share + gap / 2;
        const to = (index + 1) * share - gap / 2;
        const large = to - from > 180 ? 1 : 0;
        return {
            tone: TONE[arc],
            dashed: arc === 'ask' || arc === 'empty',
            d:
                count === 1
                    ? ''
                    : `M ${point(from)} A ${radius} ${radius} 0 ${large} 1 ${point(to)}`,
        };
    });
});
</script>

<!-- My answers to the events of a group, around its chevron: one arc per
     event, in the colours of the answers. Decorative: the line beside it
     says the answers in words. -->
<span class="relative inline-grid size-12 shrink-0 place-items-center" aria-hidden="true">
	<svg class="absolute inset-0" width={size} height={size} viewBox="0 0 {size} {size}" fill="none">
		{#each paths as path, index (index)}
			{#if path.d}
				<path d={path.d} class={path.tone} stroke="currentColor" stroke-width={STROKE} stroke-linecap="round" stroke-dasharray={path.dashed ? '2 3' : undefined} />
			{:else}
				<circle cx={centre} cy={centre} r={radius} class={path.tone} stroke="currentColor" stroke-width={STROKE} stroke-dasharray={path.dashed ? '2 3' : undefined} />
			{/if}
		{/each}
	</svg>
	<ChevronDown size={20} class="text-surface-600-400 transition-transform motion-reduce:transition-none {open ? 'rotate-180' : ''}" />
</span>
