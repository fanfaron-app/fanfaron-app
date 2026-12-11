<script lang="ts">
import type { HTMLAttributes } from 'svelte/elements';
import InstrumentDisc from '#lib/components/InstrumentDisc.svelte';
import type { PlayabilityStatus } from '#lib/playability.ts';

/** A section's disc, with a small badge when the section needs a look, so
 *  the state never rests on colour alone:
 *  - "+N" in orange: complete only if the N "maybe" come;
 *  - "!" in red: short even if every "maybe" comes.
 *  A complete section, or one with no minimum, has no badge: on a full gig
 *  the eye goes straight to the sections that need it. Its "maybe" show in
 *  the musician list, and are spoken by the text around the disc.
 *  Decorative: the text around it says the counts and the state. */

interface Props extends HTMLAttributes<HTMLSpanElement> {
    kind: string | null;
    status: PlayabilityStatus | null;
    /** How many answered "maybe". */
    maybe: number;
    size?: 24 | 28;
}

const { kind, status, maybe, size = 28, ...rest }: Props = $props();

/** The badge: its text and its colours, or none. */
const badge = $derived.by(() => {
    if (status === 'not_playable') {
        return { text: '!', tone: 'preset-filled-error-500' };
    }
    if (status === 'uncertain') {
        return { text: `+${maybe}`, tone: 'preset-filled-warning-500' };
    }
    return null;
});
</script>

<!-- The badge's ring is the page's colour, which detaches it from the disc. -->
<span {...rest} class="relative shrink-0" aria-hidden="true">
	<InstrumentDisc {kind} {status} {size} />
	{#if badge}
		<span
			class="separator-ring absolute -right-2 -bottom-1.5 grid h-5 min-w-5 place-items-center rounded-full px-0.5 text-[10px] leading-none font-bold tabular-nums {badge.tone}"
		>
			{badge.text}
		</span>
	{/if}
</span>
