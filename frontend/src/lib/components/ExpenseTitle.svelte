<script lang="ts">
// A claim's title in a list: its category, then its details on the same line,
// muted and cut to fit.
import { type ExpenseCategoryRef, expenseTitle } from '#lib/expenses.ts';
import { plainText } from '#lib/markdown.ts';

interface Props {
    claim: { category?: ExpenseCategoryRef | null; comment?: string | null };
    class?: string;
}

const { claim, class: className = '' }: Props = $props();

const details = $derived(claim.comment ? plainText(claim.comment) : '');
</script>

<span class="truncate min-w-0 {className}">
	<span class="font-medium">{expenseTitle(claim)}</span>{#if details}<span class="text-surface-500">{` · ${details}`}</span>{/if}
</span>
