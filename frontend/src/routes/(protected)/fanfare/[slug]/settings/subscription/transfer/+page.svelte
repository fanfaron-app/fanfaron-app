<script lang="ts">
import { ExternalLink } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import {
    billingWrite,
    type CheckoutPage,
    checkedBillingOptions,
    formatPrice,
    openCheckout,
    paymentUnderWay,
    quoteOptions,
    SALES_TERMS_VERSION,
    startingInvoicee,
    startsWithinWithdrawal,
    subscriptionHref,
    totalParam,
    transferAwaited,
} from '#lib/billing.ts';
import InvoiceeFields from '#lib/components/InvoiceeFields.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import TermsConsent from '#lib/components/TermsConsent.svelte';
import { refusedWith, writeErrorMessage } from '#lib/errors.ts';
import { formatDay } from '#lib/format.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { queryErrorMessage } from '#lib/query.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const slug = $derived(page.params.slug as string);
// The amount of the year the board chose, more than the price.
const total = $derived(totalParam(page.url.searchParams.get('total')));

const billingQuery = createQuery(() => checkedBillingOptions(slug));

// A payment on its way, or a subscription already held, or a transfer awaited, closes the form: a
// second payment would go through.
$effect(() => {
    const billing = billingQuery.data;
    if (billing && (paymentUnderWay(billing) || transferAwaited(billing))) {
        goto(subscriptionHref(slug), { replaceState: true });
    }
});
// A year by transfer costs the yearly price, and follows the band's cover.
const quoteQuery = createQuery(() => quoteOptions(slug, 'yearly'));

// svelte-ignore state_referenced_locally
let invoicee = $state(startingInvoicee(undefined, page.data.fanfare.name));
// Filled once with the last name and address given, unless the board
// member started typing.
let seeded = false;
$effect(() => {
    if (seeded || !billingQuery.data) return;
    seeded = true;
    invoicee = startingInvoicee(billingQuery.data, page.data.fanfare.name);
});

let accepted = $state(false);
let immediateStart = $state(false);
let error = $state('');
// Mollie's page takes a moment to load: a second tap would ask for a second
// transfer.
let leaving = $state(false);

const pay = createMutation(() => ({
    mutationFn: () =>
        billingWrite<CheckoutPage>(slug, 'transfer-year', {
            total_cents: total,
            invoicee,
            sales_terms_version: SALES_TERMS_VERSION,
            immediate_start: immediateStart,
        }),
    onSuccess: (checkout: CheckoutPage) => {
        leaving = true;
        openCheckout(checkout);
    },
    onError: (err: Error) => {
        // The paid period now starts within the 14 days: the quote shows it,
        // and the box to ask for it.
        if (refusedWith(err, 'immediate_start_required')) quoteQuery.refetch();
        error = writeErrorMessage(err, m.subscription_failed);
    },
}));

/** Ask Mollie for the transfer details. */
function submit(e: SubmitEvent) {
    e.preventDefault();
    if (blockedOffline() || !accepted) return;
    error = '';
    pay.mutate();
}
</script>

<svelte:head>
	<title>{m.subscription_transferHeading()} - {page.data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.subscription_transferHeading()} backHref={subscriptionHref(slug)} />

<svelte:window onpageshow={(e) => { if (e.persisted) leaving = false; }} />

<form onsubmit={submit} onfocusin={() => { seeded = true; }} class="space-y-6">
	<p class="text-sm">{m.subscription_transferIntro()}</p>

	<InvoiceeFields bind:invoicee />

	{#if quoteQuery.data}
		{@const quote = quoteQuery.data}
		{@const paid = total !== null && total > quote.amount_cents ? total : null}
		<div class="card preset-tonal-primary p-4 space-y-1 text-sm">
			<p class="font-semibold">{m.subscription_transferAmount({ amount: formatPrice(paid ?? quote.amount_cents) })}</p>
			{#if paid !== null}
				<p>{m.subscription_ofWhichSupport({ support: formatPrice(paid - quote.amount_cents) })}</p>
			{/if}
			<p>
				{quote.due_now
					? m.subscription_transferPeriodNow()
					: m.subscription_transferPeriod({ start: formatDay(quote.first_due_on, true) })}
			</p>
		</div>
	{:else if quoteQuery.isError}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{queryErrorMessage(quoteQuery.error, m.subscription_failed)}</div>
	{/if}

	<TermsConsent
		bind:accepted
		bind:immediateStart
		askImmediateStart={invoicee.customer_kind === 'person' && !!quoteQuery.data && startsWithinWithdrawal(quoteQuery.data)}
	/>

	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}

	<button type="submit" class="btn preset-filled-primary-500 w-full" disabled={!quoteQuery.data || pay.isPending || leaving}>
		{#if pay.isPending || leaving}
			{m.subscription_openingPaymentPage()}
		{:else}
			{m.subscription_transferSubmit()}
			<ExternalLink size={16} aria-hidden="true" />
		{/if}
	</button>

	<p class="text-xs text-surface-600-400">{m.subscription_transferFooter()}</p>
</form>
