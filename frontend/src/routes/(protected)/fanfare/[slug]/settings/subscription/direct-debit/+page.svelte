<script lang="ts">
import { ChevronDown } from '@lucide/svelte';
import {
    createMutation,
    createQuery,
    useQueryClient,
} from '@tanstack/svelte-query';
import {
    type Billing,
    billingWrite,
    CREDITOR_ADDRESS,
    CREDITOR_ID,
    CREDITOR_NAME,
    checkedBillingOptions,
    MANDATE_TEXT_VERSION,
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
import { followUp, qk, queryErrorMessage } from '#lib/query.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const slug = $derived(page.params.slug as string);
const rhythm = $derived<Rhythm>(
    page.url.searchParams.get('rhythm') === 'yearly' ? 'yearly' : 'monthly',
);
// The amount of each period the board chose, more than the price.
const total = $derived(totalParam(page.url.searchParams.get('total')));
// The subscription holds already: the mandate only replaces the way to pay.
const changing = $derived(page.url.searchParams.has('change'));

const queryClient = useQueryClient();
const billingQuery = createQuery(() => checkedBillingOptions(slug));

// A payment on its way, or a subscription already held, closes the form: a
// second payment would go through.
$effect(() => {
    const billing = billingQuery.data;
    if (billing && !changing && paymentUnderWay(billing)) {
        goto(subscriptionHref(slug), { replaceState: true });
    }
});
const quoteQuery = createQuery(() => ({
    ...quoteOptions(slug, rhythm),
    enabled: !changing,
}));

// svelte-ignore state_referenced_locally
let invoicee = $state(startingInvoicee(undefined, page.data.fanfare.name));
// svelte-ignore state_referenced_locally
let holderName = $state(page.data.fanfare.name as string);
// Filled once with the last name and address given, unless the board
// member started typing.
let seeded = false;
$effect(() => {
    if (seeded || !billingQuery.data) return;
    seeded = true;
    invoicee = startingInvoicee(billingQuery.data, page.data.fanfare.name);
    holderName = invoicee.name;
});

let iban = $state('');
// The account debited before is offered first: Mollie keeps its IBAN, the
// app only shows its last digits.
const lastAccount = $derived(billingQuery.data?.last_account ?? null);
let useLast = $state(true);
const reusing = $derived(!!lastAccount && useLast);
let accepted = $state(false);
let immediateStart = $state(false);
let error = $state('');

const sign = createMutation(() => ({
    mutationFn: () => {
        const mandate = reusing
            ? { same_account: true, mandate_text_version: MANDATE_TEXT_VERSION }
            : {
                  holder_name: holderName,
                  iban,
                  mandate_text_version: MANDATE_TEXT_VERSION,
              };
        return changing
            ? billingWrite<Billing>(slug, 'change-to-direct-debit', mandate)
            : billingWrite<Billing>(slug, 'direct-debit', {
                  ...mandate,
                  rhythm,
                  total_cents: total,
                  invoicee,
                  sales_terms_version: SALES_TERMS_VERSION,
                  immediate_start: immediateStart,
              });
    },
    onSuccess: (billing: Billing) =>
        followUp(
            (async () => {
                queryClient.setQueryData(qk.billing(slug), billing);
                await goto(subscriptionHref(slug));
            })(),
        ),
    onError: (err: Error) => {
        // The paid period now starts within the 14 days: the quote shows it,
        // and the box to ask for it.
        if (refusedWith(err, 'immediate_start_required')) quoteQuery.refetch();
        // The account cannot be used again: the fields come back.
        if (refusedWith(err, 'no_account_to_reuse')) useLast = false;
        error = writeErrorMessage(err, m.subscription_failed);
    },
}));

/** Sign the mandate, and subscribe unless the subscription holds already. */
function submit(e: SubmitEvent) {
    e.preventDefault();
    if (blockedOffline() || !accepted) return;
    error = '';
    sign.mutate();
}
</script>

<svelte:head>
	<title>{m.subscription_debitHeading()} - {page.data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.subscription_debitHeading()} backHref={subscriptionHref(slug)} />

<form onsubmit={submit} onfocusin={() => { seeded = true; }} class="space-y-6">
	{#if changing}
		<p class="text-sm">{m.subscription_debitChangeIntro()}</p>
	{/if}

	{#if lastAccount}
		<fieldset class="space-y-2">
			<legend class="field-label">{m.subscription_accountLegend()}</legend>
			{#each [[true, m.subscription_sameAccount({ last4: lastAccount.iban_last4, holder: lastAccount.holder_name })], [false, m.subscription_otherAccount()]] as const as [same, label] (same)}
				<label class="flex items-center gap-2 rounded-lg border p-3 min-h-12 text-sm cursor-pointer has-focus-visible:outline-2 has-focus-visible:outline-primary-700-300 {useLast === same ? 'border-primary-500 preset-tonal-primary' : 'border-surface-200-800'}">
					<input type="radio" class="radio" name="account" value={same} checked={useLast === same} onchange={() => { useLast = same; }} />
					{label}
				</label>
			{/each}
		</fieldset>
	{/if}

	{#if !reusing}
		<div class="space-y-4">
			<label class="label">
				<span class="field-label">{m.subscription_holder()}</span>
				<input class="input" bind:value={holderName} required maxlength="200" autocomplete="name" />
			</label>
			<label class="label">
				<span class="field-label">{m.subscription_iban()}</span>
				<!-- An IBAN typed before the last account shows up is kept. -->
				<input class="input font-mono" bind:value={iban} oninput={() => { useLast = false; }} required maxlength="50" autocomplete="off" spellcheck="false" />
			</label>
		</div>
	{/if}

	{#if !changing}
		<InvoiceeFields bind:invoicee />

		{#if quoteQuery.data}
			<FirstPayment quote={quoteQuery.data} totalCents={total} />
		{:else if quoteQuery.isError}
			<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{queryErrorMessage(quoteQuery.error, m.subscription_failed)}</div>
		{/if}
	{/if}

	<details class="group text-sm">
		<summary class="relative -mx-3 flex items-center gap-3 rounded-lg px-3 py-3 min-h-12 cursor-pointer list-none row-press hover:bg-surface-100-900 transition-colors text-primary-700-300 [&::-webkit-details-marker]:hidden">
			<span class="flex-1">{m.subscription_mandateSummary()}</span>
			<ChevronDown size={18} aria-hidden="true" class="shrink-0 transition-transform group-open:rotate-180" />
		</summary>
		<h2 class="mt-2 font-semibold">{m.subscription_mandateTitle()}</h2>
		<p class="mt-1 text-surface-700-300">{m.subscription_mandateBody({ creditorName: CREDITOR_NAME, creditorAddress: CREDITOR_ADDRESS, creditorId: CREDITOR_ID })}</p>
	</details>

	<TermsConsent
		bind:accepted
		bind:immediateStart
		withMandate
		askImmediateStart={!changing && invoicee.customer_kind === 'person' && !!quoteQuery.data && startsWithinWithdrawal(quoteQuery.data)}
	/>

	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}

	<button type="submit" class="btn preset-filled-primary-500 w-full" disabled={(!changing && !quoteQuery.data) || sign.isPending}>
		{#if sign.isPending}
			{changing ? m.subscription_signing() : m.subscription_subscribing()}
		{:else}
			{changing ? m.subscription_debitChangeSubmit() : m.subscription_debitSubmit()}
		{/if}
	</button>

	<p class="text-xs text-surface-600-400">{m.subscription_debitFooter()}</p>
</form>
