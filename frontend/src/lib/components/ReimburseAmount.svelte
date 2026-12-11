<script lang="ts">
// The amount to reimburse on a claim. It is a field that opens the adjustment
// sheet, like the other fields that open a sheet. It shows the amount and its
// share of what was spent.
import { ChevronDown } from '@lucide/svelte';
import ReimburseFigures from '#lib/components/ReimburseFigures.svelte';
import ReimburseSheet from '#lib/components/ReimburseSheet.svelte';
import { type ExpenseCategoryRef, expenseTitle } from '#lib/expenses.ts';
import { formatAmount, formatPercent } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';
import { shareForAmount } from '#lib/reimburse.ts';

interface Props {
    claim: { amount: number; category?: ExpenseCategoryRef | null };
    /** The amount to reimburse, in cents. */
    value: number;
    onchange: (cents: number) => void;
    disabled?: boolean;
    /** The visible label next to the field, kept in its accessible name. */
    name?: string;
    /** In a column of a claim table: the share hides on a narrow page. */
    compact?: boolean;
    class?: string;
}

const {
    claim,
    value,
    onchange,
    disabled = false,
    name,
    compact = false,
    class: className = '',
}: Props = $props();

let open = $state(false);

const label = $derived(
    `${formatAmount(value)} · ${formatPercent(shareForAmount(claim.amount, value), { decimals: 1 })}`,
);
</script>

<button
	type="button"
	class="input flex items-center justify-end gap-2 px-3 pointer-coarse:min-h-11 press-instant transition-colors {className}"
	aria-haspopup="dialog"
	aria-label={name ? `${name} ${label}` : m.reimburse_adjust({ amount: label })}
	{disabled}
	onclick={() => (open = true)}
>
	<ReimburseFigures spent={claim.amount} cents={value} {compact} />
	<ChevronDown size={16} class="shrink-0 text-surface-400" />
</button>

<ReimburseSheet
	bind:open
	title={expenseTitle(claim)}
	spent={claim.amount}
	rate={claim.category?.rate ?? null}
	{value}
	onapply={onchange}
/>
