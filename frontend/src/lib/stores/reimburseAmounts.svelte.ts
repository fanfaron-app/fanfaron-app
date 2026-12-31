import { SvelteMap } from 'svelte/reactivity';
import { startingAmount } from '#lib/reimburse.ts';

/** A pending claim, as far as its amount to reimburse goes. */
interface PendingClaim {
    id: string;
    /** What was spent, in cents. */
    amount: number;
    category?: { rate: number } | null;
}

/** An amount the board set, in cents, with what the claim held at the time. */
interface SetAmount {
    cents: number;
    spent: number;
    start: number;
}

// The amounts the board set and has not settled yet, by claim. A claim's own
// page and its musician's page both settle it, so an amount set on one shows
// on the other. They last until the board leaves the expenses, whose layout
// forgets them: an amount set days ago must not be settled by surprise.
const amounts = new SvelteMap<string, SetAmount>();

/** The amount to reimburse on a claim: the one the board set, or the one the
 *  claim starts from. A claim whose amount or category share changed since
 *  starts over: what was set was a decision on the claim as it was. */
export function amountToReimburse(claim: PendingClaim): number {
    const set = amounts.get(claim.id);
    const start = startingAmount(claim);
    return set?.spent === claim.amount && set.start === start
        ? set.cents
        : start;
}

/** Set the amount to reimburse on a claim, in cents. */
export function setAmountToReimburse(claim: PendingClaim, cents: number): void {
    amounts.set(claim.id, {
        cents,
        spent: claim.amount,
        start: startingAmount(claim),
    });
}

/** Forget every amount set, when the board leaves the expenses. */
export function forgetAmountsToReimburse(): void {
    amounts.clear();
}
