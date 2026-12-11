import { describe, expect, it } from 'vitest';
import { arrowTarget, tabStop } from './radio-group';

/** Options 1 is disabled, as the roles the last board member cannot take. */
const secondDisabled = (index: number) => index === 1;

describe('arrowTarget', () => {
    it('moves to the next option and wraps around', () => {
        expect(arrowTarget('ArrowRight', 0, 3)).toBe(1);
        expect(arrowTarget('ArrowDown', 2, 3)).toBe(0);
    });

    it('moves to the previous option and wraps around', () => {
        expect(arrowTarget('ArrowLeft', 1, 3)).toBe(0);
        expect(arrowTarget('ArrowUp', 0, 3)).toBe(2);
    });

    it('ignores any other key', () => {
        expect(arrowTarget('Enter', 0, 3)).toBeNull();
        expect(arrowTarget('Tab', 0, 3)).toBeNull();
    });

    it('starts from either end when nothing is selected', () => {
        expect(arrowTarget('ArrowRight', -1, 3)).toBe(0);
        expect(arrowTarget('ArrowLeft', -1, 3)).toBe(2);
    });

    it('skips disabled options', () => {
        expect(arrowTarget('ArrowRight', 0, 3, secondDisabled)).toBe(2);
        expect(arrowTarget('ArrowLeft', 2, 3, secondDisabled)).toBe(0);
    });

    it('stays put when no other option can be chosen', () => {
        expect(arrowTarget('ArrowRight', 1, 3, (i) => i !== 1)).toBeNull();
        expect(arrowTarget('ArrowRight', 0, 0)).toBeNull();
    });
});

describe('tabStop', () => {
    it('is the selected option', () => {
        expect(tabStop(2, 3)).toBe(2);
    });

    it('is the first option that can be chosen when none is selected', () => {
        expect(tabStop(-1, 3, (i) => i === 0)).toBe(1);
    });
});
