<script lang="ts">
import AnswerDisc from '#lib/components/AnswerDisc.svelte';
import type { answerTotals } from '#lib/event-musicians.ts';
import * as m from '#lib/paraglide/messages.js';

/** How many musicians gave each answer, each with its disc: the same row in
 *  "Who is coming" and at the top of the musician list. Answers nobody gave
 *  are left out. With `onpick`, each count is a button that leads to its
 *  group in the list. */

interface Props {
    totals: ReturnType<typeof answerTotals>;
    /** Go to the group of an answer (`NOT_ANSWERED` for no answer). */
    onpick?: (status: string) => void;
}

const { totals, onpick }: Props = $props();

const COUNTS = $derived(
    [
        {
            key: 'PRESENT',
            status: 'PRESENT',
            text: m.eventDetail_presentCount({ count: totals.present }),
            n: totals.present,
        },
        {
            key: 'MAYBE',
            status: 'MAYBE',
            text: m.eventDetail_maybeCount({ count: totals.maybe }),
            n: totals.maybe,
        },
        {
            key: 'ABSENT',
            status: 'ABSENT',
            text: m.eventDetail_absentCount({ count: totals.absent }),
            n: totals.absent,
        },
        {
            key: 'NOT_ANSWERED',
            status: null,
            text: m.eventDetail_noAnswerCount({ count: totals.none }),
            n: totals.none,
        },
    ].filter((c) => c.n > 0),
);
</script>

{#if onpick}
	<div class="flex flex-wrap gap-1.5">
		{#each COUNTS as item (item.key)}
			<button
				type="button"
				class="relative flex h-9 items-center gap-1.5 rounded-full border border-surface-200-800 pl-1.5 pr-3 text-sm text-surface-700-300 button-press"
				data-answer-count={item.key}
				onclick={() => onpick(item.key)}
			>
				<AnswerDisc status={item.status} size={24} />
				{item.text}
			</button>
		{/each}
	</div>
{:else}
	<!-- Spans, not a list: this variant sits inside a link. -->
	<span class="flex flex-wrap gap-x-4 gap-y-1.5 text-sm text-surface-700-300">
		{#each COUNTS as item (item.key)}
			<span class="flex items-center gap-1.5" data-answer-count={item.key}>
				<AnswerDisc status={item.status} size={20} />
				{item.text}
			</span>
		{/each}
	</span>
{/if}
