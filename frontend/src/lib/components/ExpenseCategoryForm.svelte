<script lang="ts">
// The form of a category, shared by the add and edit pages: its name and the
// share of a claim it reimburses by default.
import { shareOf } from '#lib/expenses.ts';
import { formatAmount } from '#lib/format.ts';
import { writeGuard } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    name: string;
    /** A whole percentage; null while the field is empty. */
    rate: number | null;
    error: string;
    submitting: boolean;
    submitLabel: string;
    onsubmit: (event: SubmitEvent) => void;
}

let {
    name = $bindable(),
    rate = $bindable(),
    error,
    submitting,
    submitLabel,
    onsubmit,
}: Props = $props();

// The example below shows the share on this amount, in euros.
const EXAMPLE_CENTS = 2500;

const share = $derived.by(() => {
    if (rate === null || !Number.isInteger(rate) || rate < 0 || rate > 100) {
        return null;
    }
    return shareOf(EXAMPLE_CENTS, rate);
});
</script>

<form {onsubmit} class="space-y-4">
	<label class="label" for="expense-category-name">
		<span class="field-label">{m.expenseCategories_name()}</span>
		<input
			id="expense-category-name"
			class="input"
			bind:value={name}
			maxlength="80"
			required
		/>
	</label>

	<div class="space-y-1">
		<label class="label" for="expense-category-rate">
			<span class="field-label">{m.expenseCategories_rate()}</span>
			<span class="flex items-center gap-2">
				<input
					id="expense-category-rate"
					class="input w-24 text-right"
					type="number"
					inputmode="numeric"
					min="0"
					max="100"
					step="1"
					bind:value={rate}
					required
				/>
				<span aria-hidden="true">%</span>
			</span>
		</label>
		{#if share !== null}
			<p class="text-sm text-surface-600-400">
				{m.expenseCategories_example({
					spent: formatAmount(EXAMPLE_CENTS),
					share: formatAmount(share),
				})}
			</p>
		{/if}
	</div>

	{#if error}
		<p class="text-error-600-400 text-sm" role="alert">{error}</p>
	{/if}

	<button
		use:writeGuard
		type="submit"
		class="btn preset-filled-primary-500 w-full"
		disabled={submitting}
	>
		{submitLabel}
	</button>
</form>
