<script lang="ts">
import { formatPrice, type Quote } from '#lib/billing.ts';
import { formatDay } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    quote: Quote;
    /** A card is saved with no charge when the first payment comes later. */
    byCard?: boolean;
    /** The amount of each period the board chose, more than the price. */
    totalCents?: number | null;
}

const { quote, byCard = false, totalCents = null }: Props = $props();

// An amount from the address that is not more than the price is left out:
// the server refuses it anyway.
const total = $derived(
    totalCents !== null && totalCents > quote.amount_cents ? totalCents : null,
);
const amount = $derived(formatPrice(total ?? quote.amount_cents));
// A new price below the amount chosen changes nothing.
const nextPrice = $derived(
    quote.next_amount_cents !== null &&
        (total === null || quote.next_amount_cents > total)
        ? quote.next_amount_cents
        : null,
);
</script>

<!-- What the board must see before it confirms: what is paid now, even
     nothing, the first payment and the next ones. -->
<div class="card preset-tonal-primary p-4 space-y-1 text-sm">
	{#if quote.due_now}
		<p class="font-semibold">{m.subscription_firstPaymentToday({ amount })}</p>
	{:else}
		{#if byCard}
			<p>{m.subscription_cardNoCharge()}</p>
		{/if}
		<p class="font-semibold">
			{m.subscription_firstPaymentOn({ amount, date: formatDay(quote.first_due_on, true) })}
		</p>
	{/if}
	{#if total !== null}
		<p>{m.subscription_ofWhichSupport({ support: formatPrice(total - quote.amount_cents) })}</p>
	{/if}
	<p>{quote.rhythm === 'monthly' ? m.subscription_thenEachMonth() : m.subscription_thenEachYear()}</p>
	{#if nextPrice !== null && quote.next_price_on}
		<p>
			{m.subscription_nextPrice({
				amount: formatPrice(nextPrice),
				date: formatDay(quote.next_price_on, true),
			})}
		</p>
	{/if}
</div>
