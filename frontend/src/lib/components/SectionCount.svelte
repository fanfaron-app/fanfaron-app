<script lang="ts">
import * as m from '#lib/paraglide/messages.js';
import { PLAYABILITY_TONES, type PlayabilityStatus } from '#lib/playability.ts';

interface Props {
    present: number;
    maybe: number;
    /** How many the band needs, when it set a minimum. */
    minimum: number | null;
    status: PlayabilityStatus | null;
    /** Whether the minimum shows beside the count. It is spoken in any case. */
    showMinimum?: boolean;
}

const { present, maybe, minimum, status, showMinimum = true }: Props = $props();

const most = $derived(present + maybe);
const spoken = $derived(
    [
        maybe > 0
            ? m.eventDetail_presentRange({ from: present, to: most })
            : m.eventDetail_presentCount({ count: present }),
        ...(minimum != null
            ? [m.eventDetail_sectionMinimum({ count: minimum })]
            : []),
    ].join(', '),
);
// A complete section takes no colour: the eye goes to the ones that need it.
const tone = $derived(
    status && status !== 'playable' ? PLAYABILITY_TONES[status] : '',
);
</script>

<!-- How many come to a section. "1–2/2" is one present, two if the "maybe"
     comes, for a minimum of two. The colour is on the count, which it is
     about. A screen reader hears it all in words. -->
<span
	class="inline-block min-w-6.5 rounded-full px-1.5 text-center text-sm whitespace-nowrap tabular-nums {tone}"
	data-section-status={status ?? undefined}
>
	<span class="sr-only">{spoken}</span>
	<!-- On one line: a space would show between the numbers. -->
	<span aria-hidden="true" data-section-count><span class="font-bold">{present}{#if maybe > 0}–{most}{/if}</span>{#if showMinimum && minimum != null}/{minimum}{/if}</span>
</span>
