import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    amountText,
    type Billing,
    type Checkout,
    formatPrice,
    parseTotal,
    paymentUnderWay,
    type Quote,
    type SubscriptionInfo,
    startsWithinWithdrawal,
    totalParam,
    totalProblem,
    transferAwaited,
} from './billing';

vi.mock('#lib/paraglide/runtime.js', () => ({
    getLocale: () => 'fr',
}));

describe('the amount the board chose to pay', () => {
    it('reads euros typed with a comma, a dot or the sign', () => {
        expect(parseTotal('10')).toBe(1000);
        expect(parseTotal('10,50')).toBe(1050);
        expect(parseTotal('10.5 €')).toBe(1050);
    });

    it('reads nothing from text that is not an amount', () => {
        expect(parseTotal('')).toBeNull();
        expect(parseTotal('dix')).toBeNull();
    });

    it('must be at least the price, and at most the cap', () => {
        expect(totalProblem(599, 600, 10000)).toBe('too_low');
        expect(totalProblem(600, 600, 10000)).toBeNull();
        expect(totalProblem(null, 600, 10000)).toBe('too_low');
        expect(totalProblem(10001, 600, 10000)).toBe('too_high');
        expect(totalProblem(10000, 600, 10000)).toBeNull();
    });

    it('shows in the field as it reads back', () => {
        expect(amountText(600)).toBe('6');
        expect(amountText(1050)).toBe('10,50');
        expect(parseTotal(amountText(1050))).toBe(1050);
    });

    it('comes to the next page as whole cents', () => {
        expect(totalParam('1500')).toBe(1500);
        expect(totalParam(null)).toBeNull();
        expect(totalParam('0')).toBeNull();
        expect(totalParam('15.5')).toBeNull();
        expect(totalParam('abc')).toBeNull();
    });
});

const NOW = Date.parse('2027-03-01T12:00:00Z');
const MINUTE = 60_000;

/** A band's billing with this payment started on Mollie's page and this
 *  subscription. */
function billing(
    checkout: Partial<Checkout> | null,
    subscription: Pick<SubscriptionInfo, 'status'> | null = null,
): Billing {
    return {
        checkout: checkout && {
            kind: 'first',
            status: 'pending',
            amount_cents: 2400,
            created_at: new Date(NOW - 10 * MINUTE).toISOString(),
            ...checkout,
        },
        subscription,
    } as Billing;
}

describe('paymentUnderWay', () => {
    beforeEach(() => {
        vi.useFakeTimers({ toFake: ['Date'] });
        vi.setSystemTime(NOW);
    });

    afterEach(() => {
        vi.useRealTimers();
    });

    it.for([
        ['no payment, no subscription', billing(null), false],
        ['a pending payment', billing({ status: 'pending' }), true],
        ['an authorized payment', billing({ status: 'authorized' }), true],
        ['an open payment', billing({ status: 'open' }), false],
        ['a failed payment', billing({ status: 'failed' }), false],
        ['a transfer awaited', billing({ kind: 'transfer_year' }), false],
        [
            'a payment started 59 minutes ago',
            billing({ created_at: new Date(NOW - 59 * MINUTE).toISOString() }),
            true,
        ],
        [
            'a payment started an hour ago',
            billing({ created_at: new Date(NOW - 60 * MINUTE).toISOString() }),
            false,
        ],
        ['a subscription', billing(null, { status: 'active' }), true],
        [
            'a subscription waiting for its first payment',
            billing(null, { status: 'pending' }),
            false,
        ],
    ] as const)('%s: %s', ([, state, closed]) => {
        expect(paymentUnderWay(state)).toBe(closed);
    });
});

describe('transferAwaited', () => {
    it('is a transfer that Mollie has not settled', () => {
        expect(transferAwaited(billing({ kind: 'transfer_year' }))).toBe(true);
        expect(
            transferAwaited(
                billing({ kind: 'transfer_year', status: 'expired' }),
            ),
        ).toBe(false);
        expect(transferAwaited(billing({ kind: 'first' }))).toBe(false);
        expect(transferAwaited(billing(null))).toBe(false);
    });
});

describe('startsWithinWithdrawal', () => {
    const DAY = 86_400_000;

    /** A quote whose cover starts `days` from now. */
    function quote(days: number): Quote {
        return {
            starts_at: new Date(NOW + days * DAY).toISOString(),
        } as Quote;
    }

    it('asks for the waiver up to 14 days ahead, not beyond', () => {
        expect(startsWithinWithdrawal(quote(0), NOW)).toBe(true);
        expect(startsWithinWithdrawal(quote(13.9), NOW)).toBe(true);
        expect(startsWithinWithdrawal(quote(14), NOW)).toBe(false);
        expect(startsWithinWithdrawal(quote(30), NOW)).toBe(false);
    });
});

describe('formatPrice', () => {
    it('leaves out the cents of a whole amount', () => {
        expect(formatPrice(2400)).toMatch(/^24[\u00a0\u202f]€$/);
        expect(formatPrice(2450)).toMatch(/^24,50[\u00a0\u202f]€$/);
    });
});
