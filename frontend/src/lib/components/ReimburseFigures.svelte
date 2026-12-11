<script lang="ts">
// An amount to reimburse and the share it is of what was spent. Both keep a
// fixed number of decimals and a fixed width, so that in a column of them
// amounts and shares line up.
import { formatAmount, formatPercent } from '#lib/format.ts';
import { shareForAmount } from '#lib/reimburse.ts';

interface Props {
    /** What was spent, in cents. */
    spent: number;
    /** The amount to reimburse, in cents. */
    cents: number;
    /** Whether the share shows. */
    share?: boolean;
    /** In a column of a claim table: on a page narrower than 20.5rem, the share
     *  hides to leave the amounts room. The sheet still shows it. */
    compact?: boolean;
    class?: string;
}

const {
    spent,
    cents,
    share = true,
    compact = false,
    class: className = '',
}: Props = $props();

const narrowHide = $derived(compact ? '@max-[20.5rem]:hidden' : '');
</script>

<span class="inline-flex items-baseline gap-1 tabular-nums whitespace-nowrap {className}">
	<span class="font-semibold">{formatAmount(cents)}</span>
	{#if share}
		<span aria-hidden="true" class="text-sm text-surface-400 {narrowHide}">·</span>
		<span class="inline-block min-w-[7ch] text-right text-sm font-normal text-surface-600-400 {narrowHide}">{formatPercent(shareForAmount(spent, cents), { decimals: 1, fixed: true })}</span>
	{/if}
</span>
