<script lang="ts">
// A card of claims in two columns, what was spent and what was reimbursed,
// each row a link to its claim. It sits in the page's claim grid (see
// claim-grid.ts), so its columns line up with the page's other cards.
import { ArrowRight, Paperclip } from '@lucide/svelte';
import {
    CLAIM_ARROW,
    CLAIM_CARD,
    CLAIM_GRID,
    CLAIM_ROW,
    CLAIM_SPENT,
    CLAIM_TITLE,
} from '#lib/claim-grid.ts';
import ClaimHeader from '#lib/components/ClaimHeader.svelte';
import type { ExpenseItem } from '#lib/components/ExpenseList.svelte';
import ExpenseTitle from '#lib/components/ExpenseTitle.svelte';
import ReimburseFigures from '#lib/components/ReimburseFigures.svelte';
import { expenseStatusBadge, expenseStatusLabel } from '#lib/expenses.ts';
import { formatAmount } from '#lib/format.ts';
import { plainText } from '#lib/markdown.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    claims: ExpenseItem[];
    /** The address of a claim of the table. */
    href: (claim: ExpenseItem) => string;
    /** The line under a claim's title: its event, or who made it. None
     *  when empty. */
    context: (claim: ExpenseItem) => string;
    /** Whether a last row adds up the two columns. */
    total?: boolean;
    /** Whether a reimbursed claim shows the share it got. */
    share?: boolean;
    /** Whether the table has its own columns, sized to its own amounts,
     *  rather than those of the page's claim grid. */
    standalone?: boolean;
}

const {
    claims,
    href,
    context,
    total = false,
    share = true,
    standalone = false,
}: Props = $props();

// With the share, or in columns of its own, the amount ends at the column's
// edge. In the page's grid without the share, the column is as wide as the
// fields of a pending card: the amount starts it, by the arrow.
const reimbursedCell = $derived(
    share || standalone ? 'justify-self-end' : 'justify-self-start',
);

const spentTotal = $derived(claims.reduce((sum, c) => sum + c.amount, 0));
const reimbursedTotal = $derived(
    claims.reduce((sum, c) => sum + (c.reimbursed_amount ?? 0), 0),
);
</script>

{#if standalone}
	<div class="@container">
		<div class={CLAIM_GRID}>{@render table()}</div>
	</div>
{:else}
	{@render table()}
{/if}

{#snippet table()}
	<div class="{CLAIM_CARD} gap-y-2">
		<ClaimHeader />
		{#each claims as c, i (c.id)}
			{#if i > 0}
				<!-- Its own line: a border on the row would follow its rounded
				     corners, which are there for the hover. -->
				<div aria-hidden="true" class="col-span-full h-px bg-surface-200-800"></div>
			{/if}
			<a
				href={href(c)}
				class="{CLAIM_ROW} gap-y-1 -mx-2 px-2 py-1.5 rounded-base hover:bg-surface-100-900 transition-colors"
			>
				<span class={CLAIM_TITLE}>
					<span class="flex items-center gap-1 min-w-0">
						<ExpenseTitle claim={c} class="text-sm" />
						{#if c.attachments.length > 0}
							<Paperclip size={13} class="text-surface-400 shrink-0" />
						{/if}
					</span>
					{#if context(c)}
						<span class="block text-xs text-surface-400 truncate">{context(c)}</span>
					{/if}
				</span>
				<span class={CLAIM_SPENT}>
					<span class="sr-only">{m.expenses_spent()}</span>
					{formatAmount(c.amount)}
				</span>
				<ArrowRight aria-hidden="true" size={14} class={CLAIM_ARROW} />
				<span class={reimbursedCell}>
					{#if c.status === 'REIMBURSED' && c.reimbursed_amount != null}
						<span class="sr-only">{m.expenses_reimbursedAmount()}</span>
						<ReimburseFigures spent={c.amount} cents={c.reimbursed_amount} {share} compact class="text-sm" />
					{:else}
						<span class="badge text-xs {expenseStatusBadge(c.status)}">{expenseStatusLabel(c.status)}</span>
					{/if}
				</span>
				{#if c.board_note}
					<span class="col-span-full text-xs text-surface-600-400 truncate">
						{m.expenses_noteValue({ note: plainText(c.board_note) })}
					</span>
				{/if}
			</a>
		{/each}
		<!-- With one claim, a total would only repeat it. -->
		{#if total && claims.length > 1}
			<div class="{CLAIM_ROW} gap-y-1 border-t border-surface-300-700 pt-2">
				<span class="{CLAIM_TITLE} font-semibold">{m.expenses_total()}</span>
				<span class={CLAIM_SPENT}>
					<span class="sr-only">{m.expenses_spent()}</span>
					{formatAmount(spentTotal)}
				</span>
				<ArrowRight aria-hidden="true" size={14} class={CLAIM_ARROW} />
				<span class={reimbursedCell}>
					<span class="sr-only">{m.expenses_reimbursedAmount()}</span>
					<ReimburseFigures spent={spentTotal} cents={reimbursedTotal} {share} compact />
				</span>
			</div>
		{/if}
	</div>
{/snippet}
