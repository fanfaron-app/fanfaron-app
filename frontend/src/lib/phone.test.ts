import { describe, expect, it } from 'vitest';
import { formatPhone, isValidPhone } from '#lib/phone.ts';

describe('isValidPhone', () => {
    it('accepts a French mobile number in 06 or 07', () => {
        expect(isValidPhone('06 12 34 56 78', 'FR')).toBe(true);
        expect(isValidPhone('07 45 67 89 01', 'FR')).toBe(true);
    });

    it('refuses a number in a range given to nobody, as the server does', () => {
        expect(isValidPhone('07 12 34 56 78', 'FR')).toBe(false);
    });

    it('refuses a landline, which cannot receive the code by text message', () => {
        expect(isValidPhone('05 56 12 34 56', 'FR')).toBe(false);
    });

    it('reads a number with its country code whatever the region', () => {
        expect(isValidPhone('+33 6 12 34 56 78', 'DE')).toBe(true);
    });
});

describe('formatPhone', () => {
    it('shows a stored number in its national convention', () => {
        expect(formatPhone('+33612345678')).toBe('06 12 34 56 78');
    });

    it('still shows a landline in its national convention', () => {
        expect(formatPhone('+33556123456')).toBe('05 56 12 34 56');
    });
});
