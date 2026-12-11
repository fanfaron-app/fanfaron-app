<script lang="ts">
import {
    createMutation,
    createQuery,
    useQueryClient,
} from '@tanstack/svelte-query';
import {
    type Billing,
    billingOptions,
    billingWrite,
    formatCoverDay,
    formatPrice,
    subscriptionHref,
} from '#lib/billing.ts';
import PageHeader from '#lib/components/PageHeader.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { followUp, qk, queryErrorMessage } from '#lib/query.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const slug = $derived(page.params.slug as string);
const band = $derived(page.data.fanfare.name as string);

const queryClient = useQueryClient();
const billingQuery = createQuery(() => billingOptions(slug));
const subscription = $derived(billingQuery.data?.subscription ?? null);
const person = $derived(
    billingQuery.data?.invoicee?.customer_kind === 'person',
);

let error = $state('');

const cancel = createMutation(() => ({
    mutationFn: () => billingWrite<Billing>(slug, 'cancel'),
    onSuccess: (billing: Billing) =>
        followUp(
            (async () => {
                queryClient.setQueryData(qk.billing(slug), billing);
                await goto(subscriptionHref(slug));
            })(),
        ),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.subscription_failed);
    },
}));

// Nothing to cancel: back to the subscription. Once cancelled here, the
// mutation goes back itself.
$effect(() => {
    if (!billingQuery.data || cancel.isPending || cancel.isSuccess) return;

    if (
        !subscription ||
        subscription.status === 'pending' ||
        (subscription.cancelled_at && !subscription.cancel_refunds)
    ) {
        goto(subscriptionHref(slug), { replaceState: true });
    }
});

/** Cancel the subscription. */
function submit(e: SubmitEvent) {
    e.preventDefault();
    if (blockedOffline()) return;

    error = '';
    cancel.mutate();
}
</script>

<svelte:head>
	<title>{m.subscription_cancel()} - {band} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.subscription_cancel()} backHref={subscriptionHref(slug)} />

{#if billingQuery.isPending}
	<div class="skeleton-delayed" aria-hidden="true">
		<div class="h-24 rounded-lg bg-surface-100-900 animate-pulse"></div>
	</div>
{:else if billingQuery.isError}
	<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{queryErrorMessage(billingQuery.error, m.subscription_failed)}</div>
{:else if subscription}
	<form onsubmit={submit} class="space-y-6">
		<div class="space-y-2 text-sm">
			{#if subscription.cancel_refunds}
				<p>{m.subscription_cancelRefund({ amount: formatPrice(subscription.amount_cents) })}</p>
				{#if person}
					<p>{m.subscription_cancelWithdrawal()}</p>
				{/if}
			{:else if subscription.cancel_ends_now}
				<p>{m.subscription_cancelNow()}</p>
			{:else}
				<p>{m.subscription_cancelAtEnd()}</p>
			{/if}
			{#if subscription.cover_state_if_cancelled === 'read_only'}
				<p class="font-semibold">{m.subscription_cancelReadOnly({ band })}</p>
			{:else if subscription.covered_until_if_cancelled}
				<p class="font-semibold">
					{m.subscription_cancelOpenUntil({ band, date: formatCoverDay(subscription.covered_until_if_cancelled) })}
				</p>
			{/if}
			<p>{m.subscription_cancelAgain()}</p>
		</div>

		{#if error}
			<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
		{/if}

		<button type="submit" class="btn preset-filled-error-500 w-full" disabled={cancel.isPending}>
			{#if cancel.isPending}
				{m.subscription_cancelling()}
			{:else}
				{subscription.cancel_refunds ? m.subscription_cancelRefundSubmit() : m.subscription_cancel()}
			{/if}
		</button>
	</form>
{/if}
