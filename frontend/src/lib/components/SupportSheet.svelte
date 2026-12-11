<script lang="ts">
// The sheet where the board chooses to pay more than the price for each
// period. It types the total; the part above the price shows as it types.

import { untrack } from 'svelte';
import {
    amountText,
    formatPrice,
    parseTotal,
    type Rhythm,
    totalProblem,
} from '#lib/billing.ts';
import Sheet from '#lib/components/Sheet.svelte';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    open: boolean;
    rhythm: Rhythm;
    /** The price of the next payment, in cents. */
    priceCents: number;
    /** The most the band may choose, in cents. */
    capCents: number;
    /** The amount the field opens with, in cents. */
    startCents: number;
    /** Why the last save failed, if it did. */
    error?: string;
    busy?: boolean;
    onsave: (cents: number) => void;
}

let {
    open = $bindable(),
    rhythm,
    priceCents,
    capCents,
    startCents,
    error = '',
    busy = false,
    onsave,
}: Props = $props();

const formId = $props.id();
let text = $state('');
let touched = $state(false);

// Each opening starts from the amount given. A refetch while the sheet is
// open leaves what the board types.
$effect(() => {
    if (!open) return;
    text = amountText(untrack(() => startCents));
    touched = false;
});

const cents = $derived(parseTotal(text));
const problem = $derived(totalProblem(cents, priceCents, capCents));
const perPeriod = $derived(
    rhythm === 'monthly' ? m.subscription_perMonth : m.subscription_perYear,
);

/** The message of the problem, once the board has typed. */
const problemText = $derived.by(() => {
    if (!touched || problem === null) return '';
    if (problem === 'too_low') {
        return m.subscription_supportTooLow({
            price: formatPrice(priceCents),
        });
    }
    const cap = formatPrice(capCents);
    return rhythm === 'monthly'
        ? m.subscription_supportTooHighMonthly({ cap })
        : m.subscription_supportTooHighYearly({ cap });
});

/** Save the amount, unless it cannot be paid. */
function save(event: SubmitEvent) {
    event.preventDefault();
    touched = true;
    if (problem !== null || cents === null) return;
    onsave(cents);
}
</script>

<Sheet
	bind:open
	title={m.subscription_payMore()}
	description={m.subscription_supportSheetBody({ price: perPeriod({ amount: formatPrice(priceCents) }) })}
	width="sm"
>
	<form id={formId} class="space-y-2" onsubmit={save} novalidate>
		<label class="label">
			<span class="field-label">
				{rhythm === 'monthly' ? m.subscription_supportAmountMonthly() : m.subscription_supportAmountYearly()}
			</span>
			<span class="relative block">
				<input
					class="input h-12 pr-9 text-lg font-semibold"
					inputmode="decimal"
					autocomplete="off"
					bind:value={text}
					onblur={() => { touched = true; }}
					aria-invalid={problemText !== ''}
					aria-describedby={problemText ? `${formId}-problem` : `${formId}-hint`}
				/>
				<span class="absolute right-3 top-1/2 -translate-y-1/2 text-surface-600-400" aria-hidden="true">€</span>
			</span>
		</label>
		{#if problemText}
			<p id="{formId}-problem" class="text-xs text-error-600-400">{problemText}</p>
		{:else if cents !== null && problem === null && cents > priceCents}
			<p class="text-sm font-medium">{m.subscription_ofWhichSupport({ support: formatPrice(cents - priceCents) })}</p>
		{/if}
		<p id="{formId}-hint" class="text-xs text-surface-600-400">{m.subscription_supportWhen()}</p>
		{#if error}
			<p class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</p>
		{/if}
	</form>

	{#snippet footer()}
		<button type="submit" form={formId} class="btn preset-filled-primary-500 w-full" disabled={busy}>
			{m.common_save()}
		</button>
	{/snippet}
</Sheet>
