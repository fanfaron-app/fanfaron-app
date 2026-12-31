import { beforeEach, describe, expect, it } from 'vitest';
import {
    amountToReimburse,
    forgetAmountsToReimburse,
    setAmountToReimburse,
} from './reimburseAmounts.svelte';

const lunch = { id: 'lunch', amount: 2500, category: { rate: 50 } };
const fuel = { id: 'fuel', amount: 3840, category: null };

beforeEach(forgetAmountsToReimburse);

describe('the amounts to reimburse', () => {
    it('start from the share of the category', () => {
        expect(amountToReimburse(lunch)).toBe(1250);
        expect(amountToReimburse(fuel)).toBe(3840);
    });

    it('keep what the board set on each claim, nothing included', () => {
        setAmountToReimburse(lunch, 750);
        setAmountToReimburse(fuel, 0);
        expect(amountToReimburse({ ...lunch })).toBe(750);
        expect(amountToReimburse(fuel)).toBe(0);
    });

    it('start over when the claim was edited since', () => {
        setAmountToReimburse(lunch, 2400);
        expect(amountToReimburse({ ...lunch, amount: 1000 })).toBe(500);
    });

    it('start over when the share of the category changed since', () => {
        setAmountToReimburse(lunch, 750);
        expect(amountToReimburse({ ...lunch, category: { rate: 100 } })).toBe(
            2500,
        );
    });

    it('are forgotten when the board leaves the expenses', () => {
        setAmountToReimburse(lunch, 750);
        forgetAmountsToReimburse();
        expect(amountToReimburse(lunch)).toBe(1250);
    });
});
