<script lang="ts">
// The sheet where the board sets the amount to reimburse. It can be typed as an
// amount or as a share of what was spent: changing one updates the other.
// Shortcuts set the usual fractions, and a link goes back to the category's
// share.
import { untrack } from 'svelte';
import SegmentedChoice from '#lib/components/SegmentedChoice.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import { displayLocale, formatAmount, formatPercent } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    amountForEuros,
    amountForFraction,
    amountForShare,
    FRACTIONS,
    matchingFraction,
    parseDecimal,
    shareForAmount,
} from '#lib/reimburse.ts';

interface Props {
    open: boolean;
    /** What the claim reads as. */
    title: string;
    /** What was spent, in cents. */
    spent: number;
    /** The share of the claim's category, or null without one. */
    rate: number | null;
    /** The amount set so far, in cents. */
    value: number;
    onapply: (cents: number) => void;
}

let {
    open = $bindable(),
    title,
    spent,
    rate,
    value,
    onapply,
}: Props = $props();

const formId = $props.id();
let cents = $state(0);
let amountText = $state('');
let shareText = $state('');
// Whether each field reads as a number. Apply waits for both: it must never
// send an amount the fields no longer show.
let amountOk = $state(true);
let shareOk = $state(true);
let amountField: HTMLInputElement | undefined = $state();

// Numbers in the app language, without grouping, so they read back.
const euroFormat = $derived(
    new Intl.NumberFormat(displayLocale(), {
        useGrouping: false,
        minimumFractionDigits: 2,
        maximumFractionDigits: 2,
    }),
);
const shareFormat = $derived(
    new Intl.NumberFormat(displayLocale(), {
        useGrouping: false,
        maximumFractionDigits: 1,
    }),
);

/** Set the amount, and write both fields from it. */
function setAmount(next: number) {
    cents = next;
    amountText = euroFormat.format(next / 100);
    shareText = shareFormat.format(shareForAmount(spent, next));
    amountOk = true;
    shareOk = true;
}

// Each opening starts from the amount set so far. So does a change of what was
// spent, as the page then forgets the amount too. Anything else that changes
// while the sheet is open leaves what the board types.
$effect(() => {
    if (!open) return;
    void spent;
    untrack(() => setAmount(value));
});

const picked = $derived(matchingFraction(spent, cents));

// The amount at the category's share. The way back to it shows when the
// fields say something else, invalid text included.
const categoryAmount = $derived(
    rate === null ? null : amountForShare(spent, rate),
);
const offCategory = $derived(
    categoryAmount !== null &&
        (!amountOk || !shareOk || categoryAmount !== cents),
);

/** Go back to the category's share. The link then goes away, so focus moves
 *  to the amount field rather than being lost. */
function backToCategory() {
    if (categoryAmount === null) return;
    setAmount(categoryAmount);
    amountField?.focus();
}

/** Follow the amount as it is typed, leaving the field as typed. An empty
 *  field, or more than was spent, is refused rather than corrected. */
function typeAmount() {
    const euros = parseDecimal(amountText);
    amountOk = euros !== null && Math.round(euros * 100) <= spent;
    if (euros === null || !amountOk) return;
    cents = amountForEuros(spent, euros);
    shareText = shareFormat.format(shareForAmount(spent, cents));
    shareOk = true;
}

/** Follow the share as it is typed, leaving the field as typed. An empty
 *  field, or more than 100 %, is refused rather than corrected. */
function typeShare() {
    const percent = parseDecimal(shareText);
    shareOk = percent !== null && percent <= 100;
    if (percent === null || !shareOk) return;
    cents = amountForShare(spent, percent);
    amountText = euroFormat.format(cents / 100);
    amountOk = true;
}

const fractions = $derived(
    FRACTIONS.map((f) => ({
        value: f.key as string,
        label: f.symbol ?? m.reimburse_all(),
    })),
);

/** Use the amount set, and close. Enter in a field does the same. */
function apply(event?: SubmitEvent) {
    event?.preventDefault();
    if (!amountOk || !shareOk) return;
    onapply(cents);
    open = false;
}
</script>

<Sheet
	bind:open
	title={m.reimburse_title()}
	description={m.reimburse_spent({ title, amount: formatAmount(spent) })}
	width="sm"
>
	<form id={formId} class="space-y-4" onsubmit={apply}>
		<div class="flex items-start gap-3">
			<label class="label flex-1 min-w-0">
				<span class="field-label">{m.reimburse_amount()}</span>
				<input
					class="input h-14 text-right text-xl font-semibold"
					inputmode="decimal"
					autocomplete="off"
					bind:this={amountField}
					bind:value={amountText}
					aria-invalid={!amountOk}
					aria-describedby={amountOk ? undefined : `${formId}-amount-error`}
					oninput={typeAmount}
					onblur={() => setAmount(cents)}
				/>
				{#if !amountOk}
					<span id="{formId}-amount-error" class="text-xs text-error-600-400">
						{m.reimburse_range({ max: formatAmount(spent) })}
					</span>
				{/if}
			</label>
			<label class="label w-28">
				<span class="field-label">{m.reimburse_share()}</span>
				<input
					class="input h-14 text-right text-xl"
					inputmode="decimal"
					autocomplete="off"
					bind:value={shareText}
					aria-invalid={!shareOk}
					aria-describedby={shareOk ? undefined : `${formId}-share-error`}
					oninput={typeShare}
					onblur={() => setAmount(cents)}
				/>
				{#if !shareOk}
					<span id="{formId}-share-error" class="text-xs text-error-600-400">
						{m.reimburse_range({ max: formatPercent(100) })}
					</span>
				{/if}
			</label>
		</div>

		<SegmentedChoice
			options={fractions}
			value={picked}
			label={m.reimburse_shortcuts()}
			onchange={(key) => {
				const fraction = FRACTIONS.find((f) => f.key === key);
				if (fraction) setAmount(amountForFraction(spent, fraction.value));
			}}
		/>

		{#if offCategory && rate !== null}
			<button
				type="button"
				class="btn-sm px-0 text-sm font-medium text-primary-800-200 hover:underline"
				onclick={backToCategory}
			>
				{m.reimburse_backToCategory({ rate: formatPercent(rate) })}
			</button>
		{/if}
	</form>

	{#snippet footer()}
		<button
			type="submit"
			form={formId}
			class="btn preset-filled-primary-500 w-full"
			disabled={!amountOk || !shareOk}
		>
			{m.reimburse_apply()}
		</button>
	{/snippet}
</Sheet>
