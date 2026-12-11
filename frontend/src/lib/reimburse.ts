// The amount the board reimburses on a claim. Helpers for its default value and
// for the adjustment sheet. Amounts are in cents, shares in percent.

import { shareOf } from '#lib/expenses.ts';

/** The shortcuts of the adjustment sheet, from the whole amount down to
 *  nothing. A claim settled at nothing is still settled: the board need not
 *  reimburse every claim of a batch. */
export const FRACTIONS = [
    { key: '1', symbol: null, value: 1 },
    { key: '3/4', symbol: '¾', value: 3 / 4 },
    { key: '2/3', symbol: '⅔', value: 2 / 3 },
    { key: '1/2', symbol: '½', value: 1 / 2 },
    { key: '1/3', symbol: '⅓', value: 1 / 3 },
    { key: '1/4', symbol: '¼', value: 1 / 4 },
    { key: '0', symbol: '0', value: 0 },
] as const;

/** Keep an amount between nothing and what was spent. */
function clamp(cents: number, spent: number): number {
    return Math.max(0, Math.min(spent, cents));
}

/** The amount a share stands for, to the cent, within what was spent. */
export function amountForShare(spent: number, percent: number): number {
    return clamp(shareOf(spent, percent), spent);
}

/** Where the reimbursed amount starts: the category's share of what was
 *  spent, or all of it without a category. */
export function startingAmount(claim: {
    amount: number;
    category?: { rate: number } | null;
}): number {
    return amountForShare(claim.amount, claim.category?.rate ?? 100);
}

/** The amount a fraction of what was spent stands for, to the cent. */
export function amountForFraction(spent: number, fraction: number): number {
    return clamp(Math.round(spent * fraction), spent);
}

/** An amount typed in euros, in cents, within what was spent. */
export function amountForEuros(spent: number, euros: number): number {
    return clamp(Math.round(euros * 100), spent);
}

/** The share an amount is of what was spent, to a tenth of a percent. */
export function shareForAmount(spent: number, cents: number): number {
    return spent > 0 ? Math.round((cents / spent) * 1000) / 10 : 0;
}

/** The fraction an amount matches exactly, if any. */
export function matchingFraction(
    spent: number,
    cents: number,
): (typeof FRACTIONS)[number]['key'] | null {
    // Nothing first: on a claim of a cent, a third also rounds to nothing.
    if (cents === 0) return '0';
    return (
        FRACTIONS.find((f) => amountForFraction(spent, f.value) === cents)
            ?.key ?? null
    );
}

/** A number as people type it: "12,50", "12.5", "12,50 €", "33,3 %", or "12,"
 *  while they are still typing. Null when it is not one. */
export function parseDecimal(text: string): number | null {
    const cleaned = text.replace(/[\s  €%]/g, '').replace(',', '.');
    if (!/^\d+(\.\d*)?$/.test(cleaned)) return null;
    return Number(cleaned);
}
