import { describe, expect, it } from 'vitest';
import { hasNoBand } from './onboarding';

describe('hasNoBand', () => {
    it('is true for an account with nothing, the demo or invitations', () => {
        expect(hasNoBand([])).toBe(true);
        expect(
            hasNoBand([{ slug: 'demo', is_pending: false, is_demo: true }]),
        ).toBe(true);
        expect(hasNoBand([{ slug: 'b', is_pending: true }])).toBe(true);
        expect(
            hasNoBand([
                { slug: 'demo', is_pending: false, is_demo: true },
                { slug: 'b', is_pending: true },
            ]),
        ).toBe(true);
    });

    it('is false once the account has a band', () => {
        expect(hasNoBand([{ slug: 'a', is_pending: false }])).toBe(false);
        expect(
            hasNoBand([
                { slug: 'a', is_pending: false },
                { slug: 'b', is_pending: true },
            ]),
        ).toBe(false);
    });
});
