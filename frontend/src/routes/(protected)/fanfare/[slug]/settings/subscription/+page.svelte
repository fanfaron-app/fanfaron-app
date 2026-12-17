<script lang="ts">
import {
    Check,
    ChevronRight,
    CircleX,
    Clock,
    CreditCard,
    FileText,
    HandHeart,
    Landmark,
    Lock,
    Mail,
    Pencil,
    Undo2,
} from '@lucide/svelte';
import {
    createMutation,
    createQuery,
    useQueryClient,
} from '@tanstack/svelte-query';
import {
    amountText,
    type Billing,
    billingOptions,
    billingWrite,
    type Checkout,
    type CheckoutPage,
    formatCoverDay,
    formatPrice,
    invoicePdfHref,
    invoicesOptions,
    onItsWay,
    openCheckout,
    parseTotal,
    paysHere,
    quoteOptions,
    RECENT_MS,
    type Rhythm,
    subscriptionHref,
    totalProblem,
    transferAwaited,
} from '#lib/billing.ts';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import SupportSheet from '#lib/components/SupportSheet.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { formatDay } from '#lib/format.ts';
import { blockedOffline, offlineGuard } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { ApiError, qk, queryErrorMessage } from '#lib/query.ts';
import { auth, userFanfares } from '#lib/stores/auth.ts';
import { isReadOnly } from '#lib/stores/readOnlyBand.ts';
import { Countdown, formatWait } from '#lib/wait.svelte.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

// Back from Mollie, the page asks Mollie what came of the payment. A bank
// that has not answered yet usually does within seconds: the page asks again
// for a minute, then says it takes longer.
const POLL_MS = 3000;
const SLOW_MS = 60_000;
// Another way to pay is offered after this wait. Sooner, a second payment
// could go through while the bank still answers the first one.
const CHOOSE_AGAIN_S = 30;

const slug = $derived(page.params.slug as string);
const band = $derived(page.data.fanfare.name as string);
const base = $derived(subscriptionHref(slug));
// The Android app only shows where the subscription stands (+layout.ts).
const web = paysHere();

let waitingSince: number | null = null;
let slow = $state(false);

/** Whether the payment was started less than an hour ago. */
function recent(checkout: Checkout): boolean {
    return Date.now() - Date.parse(checkout.created_at) < RECENT_MS;
}

/** The payment started on Mollie's page a moment ago, but a transfer. */
function recentCheckout(billing: Billing | undefined): Checkout | null {
    const checkout = billing?.checkout;
    if (!checkout || checkout.kind === 'transfer_year' || !recent(checkout)) {
        return null;
    }

    return checkout;
}

// The payment read again from Mollie, by its creation time.
let checked = $state<string | null>(null);

/** Whether the board left Mollie's page without paying, or Mollie never got
 *  the payment: read again, it is still open, or still being created. */
function abandoned(checkout: Checkout | null): boolean {
    return (
        !!checkout &&
        (checkout.status === 'open' || checkout.status === 'creating') &&
        checked === checkout.created_at
    );
}

/** Whether a payment started on Mollie's page has no answer yet. */
function waiting(billing: Billing | undefined): boolean {
    const checkout = recentCheckout(billing);
    return (
        web && !!checkout && onItsWay(checkout.status) && !abandoned(checkout)
    );
}

/** Whether the last payment of this kind failed, or was left, a moment
 *  ago. */
function justFailed(
    checkout: Checkout | null,
    kinds: Checkout['kind'][],
): boolean {
    return (
        !!checkout &&
        kinds.includes(checkout.kind) &&
        recent(checkout) &&
        (['failed', 'canceled', 'expired'].includes(checkout.status) ||
            abandoned(checkout))
    );
}

const queryClient = useQueryClient();
const billingQuery = createQuery(() => ({
    ...billingOptions(slug),
    refetchInterval: (query: { state: { data: Billing | undefined } }) => {
        if (!waiting(query.state.data)) {
            waitingSince = null;
            return false;
        }

        waitingSince ??= Date.now();
        if (Date.now() - waitingSince > SLOW_MS) {
            slow = true;
            return false;
        }

        return POLL_MS;
    },
}));
const billing = $derived(billingQuery.data);
const invoicesQuery = createQuery(() => ({
    ...invoicesOptions(slug),
    enabled: web,
}));
const invoices = $derived(invoicesQuery.data ?? []);
// Mollie sends the invoices by e-mail: the person who pays needs an address.
const noEmail = $derived(!$auth.user?.email);
const subscription = $derived(billing?.subscription ?? null);
const checkout = $derived(billing?.checkout ?? null);

// The subscription holds: paid, or with a payment to make up.
const held = $derived(
    !!subscription &&
        (subscription.status === 'active' ||
            subscription.status === 'past_due'),
);
const pastDue = $derived(subscription?.status === 'past_due');
const cancelled = $derived(!!subscription?.cancelled_at);

// The band's read-only state comes with the account, kept for a day. Once
// the band pays, or stops paying, it is read again.
const membership = $derived($userFanfares.find((f) => f.slug === slug));
let refreshedFor: string | null = null;
$effect(() => {
    if (!billing || !membership) return;

    const readOnly = billing.cover_state === 'read_only';
    if (
        readOnly === isReadOnly(membership) ||
        refreshedFor === billing.cover_state
    ) {
        return;
    }

    refreshedFor = billing.cover_state;
    auth.check(true);
});

// Mollie is asked once: the webhook may come later, or never.
let asked: string | null = null;
const check = createMutation(() => ({
    mutationFn: () => billingWrite<Billing>(slug, 'check-checkout'),
    onSuccess: async (billing: Billing) => {
        // A poll sent before the answer would bring the old state back.
        await queryClient.cancelQueries({
            queryKey: qk.billing(slug),
            exact: true,
        });
        queryClient.setQueryData(qk.billing(slug), billing);
        checked = billing.checkout?.created_at ?? null;
    },
}));
$effect(() => {
    const checkout = recentCheckout(billing);
    if (
        !web ||
        !checkout ||
        !onItsWay(checkout.status) ||
        asked === checkout.created_at
    ) {
        return;
    }

    asked = checkout.created_at;
    check.mutate();
});

// A card being changed leaves the subscription on screen. When the bank is
// slow, the board can choose again after a while.
let dismissed = $state(false);
const confirming = $derived(
    waiting(billing) && !dismissed && subscription?.status !== 'active',
);
const chooseAgainWait = new Countdown();
let countedFor: string | null = null;
$effect(() => {
    if (!confirming || !checkout || countedFor === checkout.created_at) return;

    countedFor = checkout.created_at;
    chooseAgainWait.start(CHOOSE_AGAIN_S);
});
$effect(() => () => chooseAgainWait.stop());

const notCompleted = $derived(
    web &&
        subscription?.status === 'pending' &&
        justFailed(checkout, ['verification', 'first']),
);
const cardChanging = $derived(
    subscription?.status === 'active' &&
        checkout?.kind === 'verification' &&
        waiting(billing),
);
const cardChangeRefused = $derived(
    subscription?.status === 'active' && justFailed(checkout, ['verification']),
);
const amountDueRefused = $derived(
    pastDue && justFailed(checkout, ['amount_due']),
);
// Paid on Mollie's page, the bank has not answered yet. After the wait, the
// board may pay again: a second payment is refunded.
const amountDuePaying = $derived(
    pastDue &&
        checkout?.kind === 'amount_due' &&
        waiting(billing) &&
        !dismissed,
);
const transferWaiting = $derived(web && !!billing && transferAwaited(billing));
// Covered with no end, by the team: nothing to pay.
const nothingToPay = $derived(
    !!billing &&
        !subscription &&
        billing.cover_state === 'covered' &&
        billing.covered_until === null,
);
const offering = $derived(
    web &&
        !!billing &&
        !nothingToPay &&
        !confirming &&
        (!subscription || subscription.status === 'pending'),
);

const monthlyQuery = createQuery(() => ({
    ...quoteOptions(slug, 'monthly'),
    enabled: offering,
}));
const yearlyQuery = createQuery(() => ({
    ...quoteOptions(slug, 'yearly'),
    enabled: offering,
}));
// Both quotes are read every time. svelte-query only reports a change to a
// property the page read, and `monthly && yearly` would leave the second
// unread while the first is missing: arriving first, it would never show.
const quotes = $derived.by(() => {
    const errors = [monthlyQuery.error, yearlyQuery.error];
    return {
        monthly: monthlyQuery.data,
        yearly: yearlyQuery.data,
        // A refusal says why, a lost connection does not: it shows first.
        failure:
            errors.find((e) => e instanceof ApiError) ?? errors.find(Boolean),
    };
});

let rhythm = $state<Rhythm>('monthly');
let method = $state<'direct-debit' | 'card' | 'transfer'>('direct-debit');
// A bank transfer pays one year, and one at a time: the monthly rhythm has
// none, and a band waiting for its transfer pays no other.
$effect(() => {
    if (method === 'transfer' && (rhythm === 'monthly' || transferWaiting)) {
        method = 'direct-debit';
    }
});

// Paying more than the price is ticked, never ticked for the board. The field
// then opens on the price, and the board types the total.
let support = $state(false);
let supportText = $state('');
let supportTouched = $state(false);
let supportField: HTMLInputElement | undefined = $state();
const chosenQuote = $derived(
    rhythm === 'monthly' ? quotes.monthly : quotes.yearly,
);
const supportCents = $derived(parseTotal(supportText));
const supportProblem = $derived(
    chosenQuote
        ? totalProblem(
              supportCents,
              chosenQuote.amount_cents,
              chosenQuote.max_amount_cents,
          )
        : null,
);
const supportError = $derived.by(() => {
    if (!support || !supportTouched || !chosenQuote || !supportProblem) {
        return '';
    }
    if (supportProblem === 'too_low') {
        return m.subscription_supportTooLow({
            price: formatPrice(chosenQuote.amount_cents),
        });
    }
    const cap = formatPrice(chosenQuote.max_amount_cents);
    return rhythm === 'monthly'
        ? m.subscription_supportTooHighMonthly({ cap })
        : m.subscription_supportTooHighYearly({ cap });
});

/** Open the field on the price of the rhythm picked. */
function startSupport() {
    supportTouched = false;
    supportText = chosenQuote ? amountText(chosenQuote.amount_cents) : '';
}

/** Go on to the form of the way to pay picked, with the total chosen. */
function proceed(e: SubmitEvent) {
    e.preventDefault();
    if (noEmail) return;
    let total = '';
    if (support) {
        supportTouched = true;
        if (supportProblem !== null || supportCents === null) {
            supportField?.focus();
            return;
        }
        // The price itself is paying the price.
        if (chosenQuote && supportCents > chosenQuote.amount_cents) {
            total = String(supportCents);
        }
    }
    if (method === 'transfer') {
        goto(total ? `${base}/transfer?total=${total}` : `${base}/transfer`);
        return;
    }
    goto(`${base}/${method}?rhythm=${rhythm}${total ? `&total=${total}` : ''}`);
}

let error = $state('');
// Mollie's page takes a moment to load: a second tap would start a second
// payment.
let leaving = $state(false);

/** Leave for Mollie's page, once. */
function leave(checkout: CheckoutPage) {
    leaving = true;
    openCheckout(checkout);
}

/** Show why the request failed. */
function failed(err: Error) {
    error = writeErrorMessage(err, m.subscription_failed);
}

const changeCard = createMutation(() => ({
    mutationFn: () => billingWrite<CheckoutPage>(slug, 'change-card'),
    onSuccess: leave,
    onError: failed,
}));
const payDue = createMutation(() => ({
    mutationFn: () => billingWrite<CheckoutPage>(slug, 'pay-amount-due'),
    onSuccess: leave,
    onError: failed,
}));
const resume = createMutation(() => ({
    mutationFn: () => billingWrite<Billing>(slug, 'resume'),
    onSuccess: (billing: Billing) => {
        queryClient.setQueryData(qk.billing(slug), billing);
    },
    onError: failed,
}));

// The amount of each period, chosen in a sheet once subscribed.
let sheetOpen = $state(false);
let sheetError = $state('');
let backOpen = $state(false);
const setAmount = createMutation(() => ({
    mutationFn: (total: number | null) =>
        billingWrite<Billing>(slug, 'amount', { total_cents: total }),
    onSuccess: (billing: Billing) => {
        queryClient.setQueryData(qk.billing(slug), billing);
        sheetOpen = false;
    },
}));
// The price of the next payment: what it pays, but the support.
const priceNow = $derived(
    subscription
        ? (subscription.next_payment_cents ?? subscription.amount_cents) -
              subscription.next_support_cents
        : 0,
);

/** Open the sheet on the amount chosen, or on the price. */
function openSheet() {
    if (!subscription) return;
    sheetError = '';
    sheetOpen = true;
}

/** Save the amount chosen in the sheet. */
function saveAmount(cents: number) {
    if (blockedOffline()) return;
    sheetError = '';
    setAmount.mutate(cents, {
        // The sheet may have been closed meanwhile: the page says it then.
        onError: (err: Error) => {
            const message = writeErrorMessage(err, m.subscription_failed);
            if (sheetOpen) sheetError = message;
            else error = message;
        },
    });
}

/** Go back to the price, as confirmed. Resolves to why it failed, for the
 *  dialog. */
async function backToPrice(): Promise<string | undefined> {
    if (blockedOffline()) return;
    error = '';
    try {
        await setAmount.mutateAsync(null);
    } catch (err) {
        return writeErrorMessage(err, m.subscription_failed);
    }
}

/** An amount for each period of the subscription: “10 € a month”. */
function perPeriod(cents: number, of: Rhythm): string {
    const amount = formatPrice(cents);
    return of === 'monthly'
        ? m.subscription_perMonth({ amount })
        : m.subscription_perYear({ amount });
}
const busy = $derived(
    changeCard.isPending ||
        payDue.isPending ||
        resume.isPending ||
        setAmount.isPending ||
        leaving ||
        cardChanging,
);

// Each button says it is opening Mollie's page until the browser has left.
const payingDue = $derived(payDue.isPending || (leaving && payDue.isSuccess));
const changingCard = $derived(
    changeCard.isPending || (leaving && changeCard.isSuccess),
);

/** Send one of the subscription's actions. */
function act(mutation: { mutate: () => void }) {
    if (blockedOffline()) return;

    error = '';
    mutation.mutate();
}

/** When the band first pays, as the first point of the offer. */
function firstPoint(billing: Billing, firstDueOn: string): string {
    if (billing.cover_state === 'read_only') return m.subscription_pointNow();

    const date = formatDay(firstDueOn, true);
    return billing.cover_state === 'free'
        ? m.subscription_pointFirstFree({ date })
        : m.subscription_pointFirstOn({ date });
}

const ways = $derived([
    {
        value: 'direct-debit' as const,
        label: m.subscription_methodDebit(),
        hint: m.subscription_methodDebitHint(),
    },
    {
        value: 'card' as const,
        label: m.subscription_methodCard(),
        hint: m.subscription_methodCardHint(),
    },
    {
        value: 'transfer' as const,
        label: m.subscription_methodTransfer(),
        hint: m.subscription_methodTransferHint(),
    },
]);

const rowClass =
    'relative -mx-3 w-[calc(100%+1.5rem)] flex items-center gap-3 rounded-lg px-3 py-3 min-h-12 text-left row-press hover:bg-surface-100-900 transition-colors';
</script>

<svelte:head>
	<title>{m.subscription_heading()} - {band} - Fanfaron</title>
</svelte:head>

<svelte:window onpageshow={(e) => { if (e.persisted) leaving = false; }} />

<PageHeader title={m.subscription_heading()} backHref={`/fanfare/${slug}/settings`} />

{#snippet cover(billing: Billing)}
	{#if billing.cover_state === 'read_only'}
		<div class="card preset-filled-surface-100-900 p-4 flex items-start gap-3 text-sm">
			<Lock size={20} aria-hidden="true" class="shrink-0 mt-px" />
			<p><strong>{m.subscription_readOnly({ band })}</strong> {m.subscription_readOnlyThen()}</p>
		</div>
	{:else if billing.covered_until}
		<div class="card preset-filled-surface-100-900 p-4 flex items-start gap-3 text-sm">
			<Clock size={20} aria-hidden="true" class="shrink-0 mt-px" />
			<p>
				<strong>
					{billing.cover_state === 'free'
						? m.subscription_freeUntil({ band, date: formatCoverDay(billing.covered_until) })
						: m.subscription_coveredUntil({ band, date: formatCoverDay(billing.covered_until) })}
				</strong>
				{billing.cover_state === 'free' ? m.subscription_freeThen() : m.subscription_coveredThen()}
			</p>
		</div>
	{/if}
{/snippet}

{#if billingQuery.isPending}
	<div class="skeleton-delayed" aria-hidden="true">
		<div class="h-24 rounded-lg bg-surface-100-900 animate-pulse"></div>
	</div>
{:else if !billing}
	<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{queryErrorMessage(billingQuery.error, m.subscription_failed)}</div>
{:else}
	<div class="space-y-6">
		{#if transferWaiting && checkout}
			<div class="card preset-tonal-primary p-4 space-y-1 text-sm" role="status">
				<p class="font-semibold">{m.subscription_transferWaiting({ amount: formatPrice(checkout.amount_cents) })}</p>
				<p>{m.subscription_transferWaitingHint()}</p>
			</div>
		{/if}

		{#if confirming}
			<section class="flex flex-col items-center text-center gap-3 py-8" role="status">
				<Clock size={40} aria-hidden="true" class="text-surface-600-400" />
				<h2 class="text-lg font-semibold">
					{checkout?.kind === 'amount_due' ? m.subscription_paymentConfirming() : m.subscription_confirming()}
				</h2>
				<p class="text-sm text-surface-700-300">{slow ? m.subscription_confirmingSlow() : m.subscription_confirmingHint()}</p>
				<button
					type="button"
					class="btn preset-outlined-surface-500"
					disabled={chooseAgainWait.remaining > 0}
					onclick={() => { dismissed = true; }}
				>
					{chooseAgainWait.remaining > 0
						? m.subscription_chooseAgainIn({ wait: formatWait(chooseAgainWait.remaining) })
						: m.subscription_chooseAgain()}
				</button>
			</section>
		{:else if held && subscription}
			<section class="card preset-filled-surface-100-900 p-4 space-y-4">
				<div class="flex items-center gap-2">
					<h2 class="text-lg font-semibold flex-1">{m.subscription_subscribed({ band })}</h2>
					{#if pastDue}
						<span class="badge preset-tonal-error">{m.subscription_pastDueBadge()}</span>
					{:else if cancelled}
						<span class="badge preset-tonal-warning">{m.subscription_cancelledBadge()}</span>
					{:else}
						<span class="badge preset-tonal-success">{m.subscription_activeBadge()}</span>
					{/if}
				</div>

				{#if pastDue}
					<div class="card preset-tonal-error p-3 space-y-3 text-sm" role="alert">
						<div class="space-y-1">
							{#if web && subscription.amount_due_cents !== null}
								<p class="font-semibold">{m.subscription_pastDue({ amount: formatPrice(subscription.amount_due_cents) })}</p>
							{:else}
								<p class="font-semibold">{m.subscription_pastDueNoAmount()}</p>
							{/if}
							{#if subscription.pay_by}
								<p>{m.subscription_pastDueHint({ date: formatDay(subscription.pay_by, true), band })}</p>
							{/if}
							{#if amountDueRefused}
								<p>{m.subscription_amountDueRefused()}</p>
							{/if}
						</div>
						{#if !web}
							<p>{m.subscription_onWebsite()}</p>
						{:else if amountDuePaying}
							<p role="status">{m.subscription_paymentConfirming()}</p>
						{:else if subscription.amount_due_cents !== null}
							<button type="button" class="btn preset-filled-primary-500" use:offlineGuard onclick={() => act(payDue)} disabled={busy}>
								{payingDue
									? m.subscription_openingPaymentPage()
									: m.subscription_payAmountDue({ amount: formatPrice(subscription.amount_due_cents) })}
							</button>
						{/if}
					</div>
				{/if}

				{#if cancelled}
					<div class="space-y-3 text-sm">
						<div class="space-y-1">
							<p class="font-semibold">
								{m.subscription_staysOpenUntil({
									band,
									date: billing.covered_until
										? formatCoverDay(billing.covered_until)
										: formatDay(subscription.next_due_on, true),
								})}
							</p>
							<p>{m.subscription_cancelledHint()}</p>
						</div>
						{#if web}
							<button type="button" class="btn preset-filled-primary-500" use:offlineGuard onclick={() => act(resume)} disabled={busy}>
								{m.subscription_resume()}
							</button>
						{/if}
					</div>
				{/if}

				{#if cardChanging}
					<p class="text-sm" role="status">{m.subscription_confirming()}</p>
				{:else if cardChangeRefused}
					<p class="card preset-tonal-error p-3 text-sm" role="alert">{m.subscription_cardChangeRefused()}</p>
				{/if}

				<dl class="grid grid-cols-[auto_1fr] gap-x-4 gap-y-2 text-sm">
					<dt class="text-surface-600-400">{m.subscription_plan()}</dt>
					<dd>{subscription.rhythm === 'monthly' ? m.subscription_planMonthly() : m.subscription_planYearly()}</dd>
					{#if web && subscription.next_support_cents > 0}
						<dt class="text-surface-600-400">{m.subscription_amount()}</dt>
						<dd>
							{m.subscription_amountWithSupport({
								amount: perPeriod(subscription.next_payment_cents ?? subscription.amount_cents, subscription.rhythm),
								support: formatPrice(subscription.next_support_cents),
							})}
						</dd>
					{/if}
					{#if !pastDue && !cancelled}
						<dt class="text-surface-600-400">{m.subscription_nextPayment()}</dt>
						<dd>
							{web
								? m.subscription_amountOn({ amount: formatPrice(subscription.next_payment_cents ?? subscription.amount_cents), date: formatDay(subscription.next_due_on, true) })
								: formatDay(subscription.next_due_on, true)}
							{#if web && subscription.later_amount_cents !== null && subscription.later_on}
								<span class="block text-surface-600-400">
									{m.subscription_laterAmount({ amount: formatPrice(subscription.later_amount_cents), date: formatDay(subscription.later_on, true) })}
								</span>
							{/if}
						</dd>
					{/if}
					{#if subscription.method}
						<dt class="text-surface-600-400">{m.subscription_wayToPay()}</dt>
						<dd>
							{subscription.method === 'card'
								? m.subscription_cardEnding({ last4: subscription.last4 ?? '' })
								: m.subscription_debitEnding({ last4: subscription.last4 ?? '' })}
						</dd>
					{/if}
					{#if subscription.payer_name}
						<dt class="text-surface-600-400">{m.subscription_setUpBy()}</dt>
						<dd>{subscription.payer_name}</dd>
					{/if}
				</dl>

				{#if !web && !pastDue}
					<p class="text-sm text-surface-700-300">{m.subscription_onWebsite()}</p>
				{/if}

				<!-- Seen by the board only, here: nothing else in the app shows it. -->
				{#if web && subscription.next_support_cents > 0}
					<p class="border-t border-surface-200-800 pt-3 text-sm text-surface-700-300">{m.subscription_thanks()}</p>
				{/if}
			</section>

			<!-- The actions sit under the card, as rows of the settings. Cancelling,
			     which cannot be undone, stands apart at the end. -->
			{#if web && !pastDue && !cancelled}
				<ul class="text-sm">
					<li>
						<button type="button" class={rowClass} use:offlineGuard onclick={() => act(changeCard)} disabled={busy}>
							<CreditCard size={20} aria-hidden="true" class="shrink-0 text-surface-600-400" />
							<span class="flex-1">
								{#if changingCard}
									{m.subscription_openingPaymentPage()}
								{:else}
									{subscription.method === 'card' ? m.subscription_changeCard() : m.subscription_switchToCard()}
								{/if}
							</span>
							<ChevronRight size={18} aria-hidden="true" class="shrink-0 text-surface-500" />
						</button>
					</li>
					{#if subscription.method !== 'direct_debit'}
						<li>
							<a href={`${base}/direct-debit?change=1`} class={rowClass}>
								<Landmark size={20} aria-hidden="true" class="shrink-0 text-surface-600-400" />
								<span class="flex-1">{m.subscription_switchToDebit()}</span>
								<ChevronRight size={18} aria-hidden="true" class="shrink-0 text-surface-500" />
							</a>
						</li>
					{/if}
					<!-- One more row of the same kind: no colour of its own. -->
					<li>
						<button type="button" class={rowClass} use:offlineGuard onclick={openSheet} disabled={busy}>
							{#if subscription.chosen_cents === null}
								<HandHeart size={20} aria-hidden="true" class="shrink-0 text-surface-600-400" />
								<span class="flex-1">{m.subscription_payMore()}</span>
							{:else}
								<Pencil size={20} aria-hidden="true" class="shrink-0 text-surface-600-400" />
								<span class="flex-1">{m.subscription_changeSupport()}</span>
							{/if}
							<ChevronRight size={18} aria-hidden="true" class="shrink-0 text-surface-500" />
						</button>
					</li>
					{#if subscription.chosen_cents !== null}
						<li>
							<button type="button" class={rowClass} use:offlineGuard onclick={() => { backOpen = true; }} disabled={busy}>
								<Undo2 size={20} aria-hidden="true" class="shrink-0 text-surface-600-400" />
								<span class="flex-1">{m.subscription_backToPrice({ price: perPeriod(priceNow, subscription.rhythm) })}</span>
							</button>
						</li>
					{/if}
				</ul>

				<SupportSheet
					bind:open={sheetOpen}
					rhythm={subscription.rhythm}
					priceCents={priceNow}
					capCents={subscription.max_amount_cents}
					startCents={subscription.chosen_cents ?? priceNow}
					error={sheetError}
					busy={setAmount.isPending}
					onsave={saveAmount}
				/>
				<ConfirmDialog
					bind:open={backOpen}
					description={m.subscription_backToPriceQuestion({
						price: perPeriod(priceNow, subscription.rhythm),
						date: formatDay(subscription.next_due_on, true),
						amount: formatPrice(priceNow),
					})}
					confirmLabel={m.subscription_backToPrice({ price: formatPrice(priceNow) })}
					confirmClass="btn preset-tonal"
					onConfirm={backToPrice}
				/>
			{/if}

			{#if error}
				<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
			{/if}

			{#if web && (!cancelled || subscription.cancel_refunds)}
				<ul class="text-sm">
					<li>
						<a href={`${base}/cancel`} class="{rowClass} text-error-700-300">
							<CircleX size={20} aria-hidden="true" class="shrink-0" />
							<span class="flex-1">{m.subscription_cancel()}</span>
							<ChevronRight size={18} aria-hidden="true" class="shrink-0 text-surface-500" />
						</a>
					</li>
				</ul>
			{/if}
		{:else if nothingToPay}
			<p class="card preset-filled-surface-100-900 p-4 text-sm">{m.subscription_coveredNoEnd({ band })}</p>
		{:else if !web}
			{@render cover(billing)}
			<p class="text-sm text-surface-700-300">{m.subscription_onWebsite()}</p>
		{/if}

		{#if offering}
			{#if notCompleted}
				<p class="card preset-tonal-error p-3 text-sm" role="alert">{m.subscription_notCompleted()}</p>
			{/if}

			{@render cover(billing)}

			<form onsubmit={proceed} class="space-y-5" novalidate>
				{#if quotes.monthly && quotes.yearly}
					<div>
						<h2 class="text-xl font-semibold">{m.subscription_perMonth({ amount: formatPrice(quotes.monthly.amount_cents) })}</h2>
						<p class="text-sm text-surface-600-400">{m.subscription_wholeBand()}</p>
					</div>
					<ul class="space-y-1 text-sm">
						{#each [firstPoint(billing, quotes.monthly.first_due_on), m.subscription_pointCancel(), m.subscription_pointInvoice()] as point (point)}
							<li class="flex gap-2"><Check size={16} aria-hidden="true" class="shrink-0 mt-0.5 text-success-600-400" />{point}</li>
						{/each}
					</ul>

					{#if noEmail}
						<!-- The offer stays readable; the choices wait for the address. -->
						<div class="space-y-3">
							<p class="flex items-start gap-2 text-sm">
								<Mail size={18} aria-hidden="true" class="shrink-0 mt-0.5 text-surface-600-400" />
								{m.subscription_emailNeeded()}
							</p>
							<a href="/settings/email" class="btn preset-filled-primary-500 w-full">{m.subscription_addEmail()}</a>
						</div>
					{/if}

					<fieldset class="space-y-2" disabled={noEmail}>
						<legend class="field-label">{m.subscription_rhythm()}</legend>
						<div class="grid grid-cols-2 gap-2">
							{#each [['monthly', m.subscription_monthly(), quotes.monthly], ['yearly', m.subscription_yearly(), quotes.yearly]] as const as [value, label, quote] (value)}
								<label class="flex flex-col gap-1 rounded-lg border p-3 cursor-pointer has-disabled:cursor-default has-focus-visible:outline-2 has-focus-visible:outline-primary-700-300 {rhythm === value ? 'border-primary-500 preset-tonal-primary' : 'border-surface-200-800'}">
									<span class="flex items-center gap-2 text-sm font-medium">
										<input type="radio" class="radio" name="rhythm" {value} bind:group={rhythm} onchange={() => { if (support) startSupport(); }} />
										{label}
									</span>
									<span class="text-lg font-semibold">{formatPrice(quote.amount_cents)}</span>
								</label>
							{/each}
						</div>
					</fieldset>

					<!-- Unticked: leaving it alone is the whole refusal. -->
					<fieldset disabled={noEmail} class="rounded-lg border p-3 space-y-3 {support ? 'border-primary-500 preset-tonal-primary' : 'border-dashed border-surface-300-700'}">
						<label class="flex items-start gap-2 {noEmail ? '' : 'cursor-pointer'}">
							<input type="checkbox" class="checkbox mt-0.5" bind:checked={support} onchange={() => { if (support) startSupport(); }} />
							<span class="text-sm font-medium">{m.subscription_supportBox()}</span>
						</label>
						{#if support && chosenQuote}
							<div class="pl-7 space-y-1">
								<label class="label">
									<span class="field-label">
										{rhythm === 'monthly' ? m.subscription_supportAmountMonthly() : m.subscription_supportAmountYearly()}
									</span>
									<span class="relative block">
										<input
											class="input h-12 pr-9 text-lg font-semibold"
											inputmode="decimal"
											autocomplete="off"
											bind:this={supportField}
											bind:value={supportText}
											onblur={() => { supportTouched = true; }}
											aria-invalid={supportError !== ''}
											aria-describedby="support-note"
										/>
										<span class="absolute right-3 top-1/2 -translate-y-1/2 text-surface-600-400" aria-hidden="true">€</span>
									</span>
								</label>
								<p id="support-note" class="text-xs {supportError ? 'text-error-600-400' : 'text-surface-600-400'}">
									{supportError || m.subscription_supportHint({ price: formatPrice(chosenQuote.amount_cents) })}
								</p>
							</div>
						{/if}
					</fieldset>

					<fieldset class="space-y-2" disabled={noEmail}>
						<legend class="field-label">{m.subscription_method()}</legend>
						{#each ways as way (way.value)}
							{@const unavailable = way.value === 'transfer' && (rhythm === 'monthly' || transferWaiting)}
							<label class="flex items-start gap-2 rounded-lg border p-3 has-focus-visible:outline-2 has-focus-visible:outline-primary-700-300 {unavailable ? 'opacity-60' : noEmail ? '' : 'cursor-pointer'} {method === way.value ? 'border-primary-500 preset-tonal-primary' : 'border-surface-200-800'}">
								<input type="radio" class="radio mt-0.5" name="method" value={way.value} bind:group={method} disabled={unavailable} />
								<span class="space-y-0.5">
									<span class="block text-sm font-medium">{way.label}</span>
									<span class="block text-xs text-surface-600-400">{way.hint}</span>
								</span>
							</label>
						{/each}
					</fieldset>

					<!-- What will be taken, and how often, right above the button. -->
					{#if support && chosenQuote && supportCents !== null && supportProblem === null && supportCents > chosenQuote.amount_cents}
						<dl class="border-t border-surface-200-800 pt-4 text-sm space-y-0.5">
							<div class="flex justify-between text-surface-700-300">
								<dt>{m.subscription_recapSubscription()}</dt>
								<dd class="tabular-nums">{formatPrice(chosenQuote.amount_cents)}</dd>
							</div>
							<div class="flex justify-between text-surface-700-300">
								<dt>{m.subscription_recapSupport()}</dt>
								<dd class="tabular-nums">{formatPrice(supportCents - chosenQuote.amount_cents)}</dd>
							</div>
							<div class="flex justify-between pt-1 text-base font-semibold">
								<dt>{rhythm === 'monthly' ? m.subscription_recapTotalMonthly() : m.subscription_recapTotalYearly()}</dt>
								<dd class="tabular-nums">{formatPrice(supportCents)}</dd>
							</div>
						</dl>
					{/if}

					{#if !noEmail}
						<button type="submit" class="btn preset-filled-primary-500 w-full">{m.subscription_continue()}</button>
					{/if}
				{:else if quotes.failure}
					<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{queryErrorMessage(quotes.failure, m.subscription_failed)}</div>
				{:else}
					<div class="skeleton-delayed" aria-hidden="true">
						<div class="h-40 rounded-lg bg-surface-100-900 animate-pulse"></div>
					</div>
				{/if}
			</form>
		{/if}

		{#if web && invoices.length > 0}
			<section class="space-y-1">
				<h2 class="text-base font-semibold">{m.subscription_invoicesHeading()}</h2>
				<ul class="text-sm">
					{#each invoices as invoice (invoice.id)}
						<li>
							<a href={invoicePdfHref(slug, invoice.id)} target="_blank" rel="noopener" class={rowClass}>
								<FileText size={20} aria-hidden="true" class="shrink-0 text-surface-600-400" />
								<span class="flex-1 min-w-0">
									<span class="block">
										{invoice.kind === 'credit_note'
											? m.subscription_creditNote({ number: invoice.number })
											: m.subscription_invoice({ number: invoice.number })}
									</span>
									{#if invoice.issued_at}
										<span class="block text-xs text-surface-600-400">{formatDay(invoice.issued_at)}</span>
									{/if}
								</span>
								<span class="shrink-0 tabular-nums">{formatPrice(invoice.amount_cents)}</span>
							</a>
						</li>
					{/each}
				</ul>
			</section>
		{/if}
	</div>
{/if}
