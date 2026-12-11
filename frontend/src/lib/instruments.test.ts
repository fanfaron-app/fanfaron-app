import { describe, expect, it } from 'vitest';
import { instrumentKindNames } from '#lib/instruments.ts';
import { locales } from '#lib/paraglide/runtime.js';

describe('instrumentKindNames', () => {
    it('names an instrument in every language of the app', () => {
        const names = instrumentKindNames('TRUMPET');
        expect(names).toHaveLength(locales.length);
        expect(names[locales.indexOf('en')]).toBe('Trumpet');
        expect(names[locales.indexOf('fr')]).toBe('Trompette');
    });

    it('falls back to the raw value for an unknown kind', () => {
        expect(instrumentKindNames('THEREMIN')).toEqual(
            locales.map(() => 'THEREMIN'),
        );
    });
});
