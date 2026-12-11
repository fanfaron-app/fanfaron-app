import { describe, expect, it } from 'vitest';
import {
    amountForEuros,
    amountForFraction,
    amountForShare,
    matchingFraction,
    parseDecimal,
    shareForAmount,
    startingAmount,
} from './reimburse';

describe('startingAmount', () => {
    it('starts from the category share, to the cent', () => {
        expect(startingAmount({ amount: 2500, category: { rate: 50 } })).toBe(
            1250,
        );
    });

    it('starts from the whole amount without a category', () => {
        expect(startingAmount({ amount: 3840, category: null })).toBe(3840);
        expect(startingAmount({ amount: 3840 })).toBe(3840);
    });
});

describe('the adjustment sheet', () => {
    it('takes a third of a shared car to the cent', () => {
        expect(amountForFraction(3840, 1 / 3)).toBe(1280);
    });

    it('turns a share into an amount and back', () => {
        expect(amountForShare(2500, 80)).toBe(2000);
        expect(shareForAmount(2500, 2000)).toBe(80);
        expect(shareForAmount(3840, 1280)).toBe(33.3);
    });

    it('never goes above what was spent, nor below nothing', () => {
        expect(amountForShare(2500, 150)).toBe(2500);
        expect(amountForShare(2500, -10)).toBe(0);
        expect(amountForEuros(2500, 30)).toBe(2500);
        expect(amountForEuros(2500, 12.8)).toBe(1280);
    });

    it('starts within what was spent, whatever the rate says', () => {
        expect(startingAmount({ amount: 2500, category: { rate: 150 } })).toBe(
            2500,
        );
    });

    it('reads a share of nothing as nothing', () => {
        expect(shareForAmount(0, 0)).toBe(0);
    });

    it('recognises the fraction an amount stands for', () => {
        expect(matchingFraction(3840, 1280)).toBe('1/3');
        expect(matchingFraction(2500, 2500)).toBe('1');
        expect(matchingFraction(2500, 1300)).toBeNull();
        expect(matchingFraction(2500, 0)).toBe('0');
        expect(matchingFraction(1, 0)).toBe('0');
    });
});

describe('parseDecimal', () => {
    it.each([
        ['12,50', 12.5],
        ['12.5', 12.5],
        ['12,50 €', 12.5],
        ['33,3 %', 33.3],
        ['80 %', 80],
        ['7', 7],
        ['12,', 12],
    ])('reads %s', (text, expected) => {
        expect(parseDecimal(text)).toBe(expected);
    });

    it.each(['', 'abc', '1,2,3', '-5'])('refuses %s', (text) => {
        expect(parseDecimal(text)).toBeNull();
    });
});
