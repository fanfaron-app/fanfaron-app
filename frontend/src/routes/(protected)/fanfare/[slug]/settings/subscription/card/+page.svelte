<script lang="ts">
import { ExternalLink } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import {
    billingWrite,
    type CheckoutPage,
    checkedBillingOptions,
    openCheckout,
    paymentUnderWay,
    quoteOptions,
    type Rhythm,
    SALES_TERMS_VERSION,
    startingInvoicee,
    startsWithinWithdrawal,
    subscriptionHref,
    totalParam,
} from '#lib/billing.ts';
import FirstPayment from '#lib/components/FirstPayment.svelte';
import InvoiceeFields from '#lib/components/InvoiceeFields.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import TermsConsent from '#lib/components/TermsConsent.svelte';
import { refusedWith, writeErrorMessage } from '#lib/errors.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { queryErrorMessage } from '#lib/query.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const slug = $derived(page.params.slug as string);
const rhythm = $derived<Rhythm>(
    page.url.searchParams.get('rhythm') === 'yearly' ? 'yearly' : 'monthly',
);
// The amount of each period the board chose, more than the price.
const total = $derived(totalParam(page.url.searchParams.get('total')));

const billingQuery = createQuery(() => checkedBillingOptions(slug));

// A payment on its way, or a subscription already held, closes the form: a
// second payment would go through.
$effect(() => {
    const billing = billingQuery.data;
    if (billing && paymentUnderWay(billing)) {
        goto(subscriptionHref(slug), { replaceState: true });
    }
});
const quoteQuery = createQuery(() => quoteOptions(slug, rhythm));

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
// Mollie's page takes a moment to load: a second tap would start a second
// payment.
let leaving = $state(false);

const subscribe = createMutation(() => ({
    mutationFn: () =>
        billingWrite<CheckoutPage>(slug, 'card', {
            rhythm,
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

/** Save the subscription and leave for Mollie's page. */
function submit(e: SubmitEvent) {
    e.preventDefault();
    if (blockedOffline() || !accepted) return;
    error = '';
    subscribe.mutate();
}
</script>

<svelte:head>
	<title>{m.subscription_cardHeading()} - {page.data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.subscription_cardHeading()} backHref={subscriptionHref(slug)} />

<svelte:window onpageshow={(e) => { if (e.persisted) leaving = false; }} />

<form onsubmit={submit} onfocusin={() => { seeded = true; }} class="space-y-6">
	<p class="text-sm">{m.subscription_cardIntro()}</p>

	<InvoiceeFields bind:invoicee />

	{#if quoteQuery.data}
		<FirstPayment quote={quoteQuery.data} byCard totalCents={total} />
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

	<button type="submit" class="btn preset-filled-primary-500 w-full" disabled={!quoteQuery.data || subscribe.isPending || leaving}>
		{#if subscribe.isPending || leaving}
			{m.subscription_openingPaymentPage()}
		{:else}
			{m.subscription_cardSubmit()}
			<ExternalLink size={16} aria-hidden="true" />
		{/if}
	</button>

	<p class="text-xs text-surface-600-400">{m.subscription_cardFooter()}</p>
</form>
