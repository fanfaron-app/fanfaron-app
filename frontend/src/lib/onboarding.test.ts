import { describe, expect, it } from 'vitest';
import { hasNoBand } from './onboarding';

describe('hasNoBand', () => {
    it('is true for an account with nothing or only the demo', () => {
        expect(hasNoBand([])).toBe(true);
        expect(
            hasNoBand([{ slug: 'demo', is_pending: false, is_demo: true }]),
        ).toBe(true);
    });

    it('is false once the account has a band or an invitation', () => {
        expect(hasNoBand([{ slug: 'a', is_pending: false }])).toBe(false);
        expect(hasNoBand([{ slug: 'b', is_pending: true }])).toBe(false);
        expect(
            hasNoBand([
                { slug: 'demo', is_pending: false, is_demo: true },
                { slug: 'b', is_pending: true },
            ]),
        ).toBe(false);
    });
});
