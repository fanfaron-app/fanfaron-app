import { Capacitor } from '@capacitor/core';
import { queryOptions } from '@tanstack/svelte-query';
import { apiUrl } from '#lib/api.ts';
import { displayLocale } from '#lib/format.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { apiQuery, qk } from '#lib/query.ts';
import { parseDecimal } from '#lib/reimburse.ts';

/** The date of the sales terms on /sales-terms. The server refuses a
 *  subscription whose terms are another version: an app kept in cache may
 *  show older ones. Kept equal to the server's by a backend test. */
export const SALES_TERMS_VERSION = '2026-12-09';

/** The version of the mandate text the direct debit form shows. Kept equal
 *  to the server's by a backend test. */
export const MANDATE_TEXT_VERSION = '2026-12-08';

/** The creditor on the SEPA mandate: Mollie's foundation that collects the
 *  debits for Fanfaron. Its creditor identifier holds the foundation's
 *  Dutch registration number, 50205773. */
export const CREDITOR_NAME = 'Stichting Mollie Payments';
export const CREDITOR_ADDRESS =
    'Keizersgracht 126, 1015 CW Amsterdam, Netherlands';
export const CREDITOR_ID = 'NL08ZZZ502057730000';

export type Rhythm = 'monthly' | 'yearly';
export type CustomerKind = 'organization' | 'person';
export type CoverState = 'free' | 'covered' | 'read_only';
export type SubscriptionStatus = 'pending' | 'active' | 'past_due' | 'ended';
export type PaymentStatus =
    | 'creating'
    | 'open'
    | 'pending'
    | 'authorized'
    | 'paid'
    | 'failed'
    | 'canceled'
    | 'expired';

/** The name and address on the band's invoices. A band invoiced as an
 *  organization gives its name and its SIREN or RNA number; as a person, the
 *  first and the family name of the person who pays. */
export interface Invoicee {
    customer_kind: CustomerKind;
    /** The band's name. The server makes a person's from both names. */
    name: string;
    street: string;
    postal_code: string;
    city: string;
    /** ISO 3166-1 alpha-2 code, such as "FR". */
    country: string;
    organization_number: string | null;
    given_name?: string | null;
    family_name?: string | null;
}

/** An invoice or a credit note of the band, issued by Mollie. */
export interface InvoiceDocument {
    id: string;
    kind: 'invoice' | 'credit_note';
    number: string;
    issued_at: string | null;
    amount_cents: number;
}

/** The band's subscription that has not ended. */
export interface SubscriptionInfo {
    status: SubscriptionStatus;
    rhythm: Rhythm;
    amount_cents: number;
    /** The day of the next payment. When cancelled, the first day without
     *  paid cover. */
    next_due_on: string;
    cancelled_at: string | null;
    method: 'card' | 'direct_debit' | null;
    /** The last digits of the card or of the IBAN. */
    last4: string | null;
    payer_name: string | null;
    amount_due_cents: number | null;
    /** The last day to pay the amount due. */
    pay_by: string | null;
    /** Whether cancelling now refunds the first payment. */
    cancel_refunds: boolean;
    /** Whether cancelling now ends the subscription at once: with nothing
     *  paid, past due, or with the first payment refunded. */
    cancel_ends_now: boolean;
    /** The band's state if the board cancelled now. */
    cover_state_if_cancelled: CoverState;
    /** Until when the band stays open if the board cancelled now. Null when
     *  it becomes read-only, or keeps a cover with no end. */
    covered_until_if_cancelled: string | null;
    /** What the next payment pays, the support included. */
    next_payment_cents: number | null;
    /** The part of the next payment above the price. */
    next_support_cents: number;
    /** The amount of each period the board chose last, null for the price. */
    chosen_cents: number | null;
    /** What a later payment pays, when the board chose an amount that waits
     *  for it, and the day of that payment. */
    later_amount_cents: number | null;
    later_on: string | null;
    /** The most the band may choose to pay for one period. */
    max_amount_cents: number;
}

/** The last payment the board started on Mollie's page. */
export interface Checkout {
    kind: 'verification' | 'first' | 'amount_due' | 'transfer_year';
    status: PaymentStatus;
    amount_cents: number;
    created_at: string;
}

/** The band's last account debited, to sign another mandate on it. */
export interface AccountInfo {
    holder_name: string;
    iban_last4: string;
}

/** The band's billing, as the board sees it. */
export interface Billing {
    cover_state: CoverState;
    covered_until: string | null;
    subscription: SubscriptionInfo | null;
    invoicee: Invoicee | null;
    checkout: Checkout | null;
    last_account?: AccountInfo | null;
}

/** What the band would pay, and from when. */
export interface Quote {
    rhythm: Rhythm;
    amount_cents: number;
    /** The day of the first payment. */
    first_due_on: string;
    /** A read-only band pays its first period at once. */
    due_now: boolean;
    /** When the paid cover starts. */
    starts_at: string;
    next_amount_cents: number | null;
    next_price_on: string | null;
    /** The most the band may choose to pay for one period. */
    max_amount_cents: number;
}

/** A page on Mollie to open. */
export interface CheckoutPage {
    checkout_url: string;
}

/** How long a payment started on Mollie's page is worth telling about. */
export const RECENT_MS = 3600_000;

const ON_ITS_WAY: PaymentStatus[] = [
    'creating',
    'open',
    'pending',
    'authorized',
];

/** Whether Mollie has not settled the payment yet. */
export function onItsWay(status: PaymentStatus): boolean {
    return ON_ITS_WAY.includes(status);
}

/** The API path of a band's billing. */
export function billingPath(slug: string): string {
    return `/api/fanfare/${slug}/billing`;
}

/** The band's billing, once Mollie is asked what came of the last payment
 *  started on its page. As stored when Mollie cannot be asked. */
export function checkedBillingOptions(slug: string) {
    return queryOptions({
        queryKey: [...qk.billing(slug), 'checked'],
        queryFn: () =>
            billingWrite<Billing>(slug, 'check-checkout').catch(() =>
                apiQuery<Billing>(billingPath(slug)),
            ),
        staleTime: 0,
    });
}

/** Whether the payment forms must stay closed: the bank still answers a
 *  payment started on Mollie's page, or the band subscribed already. A
 *  second payment would go through. */
export function paymentUnderWay(billing: Billing): boolean {
    const checkout = billing.checkout;
    const answering =
        !!checkout &&
        checkout.kind !== 'transfer_year' &&
        (checkout.status === 'pending' || checkout.status === 'authorized') &&
        Date.now() - Date.parse(checkout.created_at) < RECENT_MS;
    return (
        answering ||
        (!!billing.subscription && billing.subscription.status !== 'pending')
    );
}

/** Whether a transfer is awaited: a band pays one year at a time. */
export function transferAwaited(billing: Billing): boolean {
    const checkout = billing.checkout;
    return checkout?.kind === 'transfer_year' && onItsWay(checkout.status);
}

/** The band's billing. */
export function billingOptions(slug: string) {
    return queryOptions({
        queryKey: qk.billing(slug),
        queryFn: () => apiQuery<Billing>(billingPath(slug)),
        // Back from Mollie, the page must show the payment's latest state.
        staleTime: 0,
    });
}

/** The prices on the pricing page, in cents. */
export interface Prices {
    /** None while no price is set. */
    monthly_cents: number | null;
    yearly_cents: number | null;
    free_months: number;
    /** The day payments open, while it is still to come. */
    opens_on: string | null;
}

/** Prices with both amounts set. */
export type SetPrices = Prices & {
    monthly_cents: number;
    yearly_cents: number;
};

/** Whether both prices are set. The pages show an amount only then, so that
 *  they never disagree. */
export function pricesSet(prices: Prices | undefined): prices is SetPrices {
    return (
        prices !== undefined &&
        prices.monthly_cents !== null &&
        prices.yearly_cents !== null
    );
}

/** The prices of a subscription. No account needed. */
export function pricesOptions() {
    return queryOptions({
        queryKey: qk.prices(),
        queryFn: () => apiQuery<Prices>('/api/billing/prices'),
    });
}

/** What a subscription at this rhythm would cost the band. */
export function quoteOptions(slug: string, rhythm: Rhythm) {
    return queryOptions({
        queryKey: qk.quote(slug, rhythm),
        queryFn: () =>
            apiQuery<Quote>(`${billingPath(slug)}/quote?rhythm=${rhythm}`),
        staleTime: 0,
    });
}

/** The band's invoices and credit notes, newest first. */
export function invoicesOptions(slug: string) {
    return queryOptions({
        queryKey: [...qk.billing(slug), 'invoices'],
        queryFn: () =>
            apiQuery<InvoiceDocument[]>(`${billingPath(slug)}/invoices`),
    });
}

/** The PDF of a document. The server sends the browser on to the file. */
export function invoicePdfHref(slug: string, id: string): string {
    return apiUrl(`${billingPath(slug)}/invoices/${id}/pdf`);
}

/** Send a billing write, and return its answer. */
export function billingWrite<T>(
    slug: string,
    path: string,
    body?: unknown,
): Promise<T> {
    return writeJson<T>('POST', `${billingPath(slug)}/${path}`, body);
}

/** Leave for Mollie's page. The app comes back to the subscription page. */
export function openCheckout(page: CheckoutPage): void {
    window.location.assign(page.checkout_url);
}

/** Whether this app may lead to a payment. The app stores forbid it in the
 *  native apps: only the website does. */
export function paysHere(): boolean {
    return Capacitor.getPlatform() === 'web';
}

/** The page of the band's subscription. */
export function subscriptionHref(slug: string): string {
    return `/fanfare/${slug}/settings/subscription`;
}

const WITHDRAWAL_MS = 14 * 24 * 3600 * 1000;

/** The name and address to fill the form with: the last ones given, or the
 *  band's name in France. */
export function startingInvoicee(
    billing: Billing | undefined,
    bandName: string,
): Invoicee {
    return billing?.invoicee
        ? { ...billing.invoicee }
        : {
              customer_kind: 'organization',
              name: bandName,
              street: '',
              postal_code: '',
              city: '',
              country: 'FR',
              organization_number: null,
              given_name: null,
              family_name: null,
          };
}

/** Whether the paid period starts within the 14 days a consumer has to
 *  withdraw: the consumer then asks for it expressly. */
export function startsWithinWithdrawal(
    quote: Quote,
    now = Date.now(),
): boolean {
    return Date.parse(quote.starts_at) - now < WITHDRAWAL_MS;
}

/** The end of a cover, as the day in France it falls on: the first day
 *  without it. The band's days are counted in France, wherever the reader
 *  is. */
export function formatCoverDay(iso: string): string {
    return new Date(iso).toLocaleDateString(displayLocale(), {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
        timeZone: 'Europe/Paris',
    });
}

/** A price, without decimals when it is a whole amount: “10 €”. */
export function formatPrice(cents: number): string {
    return new Intl.NumberFormat(displayLocale(), {
        style: 'currency',
        currency: 'EUR',
        minimumFractionDigits: cents % 100 === 0 ? 0 : 2,
    }).format(cents / 100);
}

/** What is wrong with an amount the board chose to pay for each period. */
export type TotalProblem = 'too_low' | 'too_high';

/** The amount of each period the board typed, in cents, or null when it does
 *  not read as an amount. */
export function parseTotal(text: string): number | null {
    const euros = parseDecimal(text);
    return euros === null ? null : Math.round(euros * 100);
}

/** Why the amount typed cannot be paid: it must be at least the price, and
 *  at most the cap. Null when it can; the price itself pays the price. Text
 *  that does not read as an amount counts as too low. */
export function totalProblem(
    cents: number | null,
    priceCents: number,
    capCents: number,
): TotalProblem | null {
    if (cents === null || cents < priceCents) return 'too_low';
    if (cents > capCents) return 'too_high';
    return null;
}

/** An amount in euros as the field shows it: “6” or “6,50”, in the app
 *  language, so that it reads back. */
export function amountText(cents: number): string {
    return new Intl.NumberFormat(displayLocale(), {
        useGrouping: false,
        minimumFractionDigits: cents % 100 === 0 ? 0 : 2,
        maximumFractionDigits: 2,
    }).format(cents / 100);
}

/** The amount of each period chosen on the subscription page, as the next
 *  page reads it from its address: whole cents, or null for the price. */
export function totalParam(value: string | null): number | null {
    if (value === null || !/^\d+$/.test(value)) return null;
    const cents = Number(value);
    return cents > 0 ? cents : null;
}
