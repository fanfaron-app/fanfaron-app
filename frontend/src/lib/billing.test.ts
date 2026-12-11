import { describe, expect, it, vi } from 'vitest';
import { amountText, parseTotal, totalParam, totalProblem } from './billing';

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
