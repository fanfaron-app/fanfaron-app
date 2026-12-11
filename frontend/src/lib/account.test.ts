import { describe, expect, it } from 'vitest';
import { accountIdentifier } from './account';

describe('accountIdentifier', () => {
    it('shows the email when there is one', () => {
        expect(
            accountIdentifier({
                email: 'camille@example.com',
                phone: '+33612345678',
            }),
        ).toBe('camille@example.com');
    });

    it('shows the phone number in its national format otherwise', () => {
        expect(accountIdentifier({ email: null, phone: '+33612345678' })).toBe(
            '06 12 34 56 78',
        );
    });

    it('is empty for an account with neither', () => {
        expect(accountIdentifier({ email: null, phone: null })).toBe('');
    });
});
