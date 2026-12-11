import { describe, expect, it } from 'vitest';
import { playsAt } from './attendance';

describe('playsAt', () => {
    it('is true for a musician who comes, or may come', () => {
        expect(playsAt('PRESENT')).toBe(true);
        expect(playsAt('MAYBE')).toBe(true);
    });

    it('is false for an absent musician or no answer', () => {
        expect(playsAt('ABSENT')).toBe(false);
        expect(playsAt(null)).toBe(false);
    });
});
