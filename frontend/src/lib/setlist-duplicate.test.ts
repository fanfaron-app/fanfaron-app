import { describe, expect, it, vi } from 'vitest';
import { copyName } from './setlist-duplicate';

vi.mock('#lib/paraglide/runtime.js', async (importOriginal) => ({
    ...(await importOriginal<object>()),
    getLocale: () => 'en',
}));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));

describe('copyName', () => {
    it('marks the name as a copy', () => {
        expect(copyName('Summer')).toBe('Summer (copy)');
    });

    it('keeps a name that fits the 200 characters the server stores', () => {
        const name = 'a'.repeat(193);
        expect(copyName(name)).toBe(`${name} (copy)`);
    });

    it('cuts a longer name so that the mark still fits', () => {
        const copy = copyName('a'.repeat(194));
        expect(copy).toBe(`${'a'.repeat(192)}… (copy)`);
        expect(copy).toHaveLength(200);
    });

    it('never cuts an emoji in half', () => {
        // The trumpet takes two UTF-16 units, the last ones the cut keeps.
        const copy = copyName(`${'a'.repeat(191)}🎺${'b'.repeat(10)}`);
        expect(copy).toBe(`${'a'.repeat(191)}… (copy)`);
        expect(copy.isWellFormed()).toBe(true);
    });
});
