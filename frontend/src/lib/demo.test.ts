import { describe, expect, it, vi } from 'vitest';
import { demoBand, secondDemoBand } from '#lib/demo.ts';
import type { Fanfare } from '#lib/stores/auth.ts';

vi.mock('$app/navigation', () => ({ goto: vi.fn() }));

/** A band of the account, with the given flags. */
function band(slug: string, flags: Partial<Fanfare> = {}): Fanfare {
    return { slug, is_pending: false, ...flags } as Fanfare;
}

describe('demoBand', () => {
    it('finds the demo, not its second band', () => {
        const fanfares = [
            band('harbour', { is_demo: true, is_second_demo: true }),
            band('demo', { is_demo: true }),
            band('real'),
        ];

        expect(demoBand(fanfares)?.slug).toBe('demo');
        expect(secondDemoBand(fanfares)?.slug).toBe('harbour');
    });

    it('finds nothing in an account without a demo', () => {
        expect(demoBand([band('real')])).toBeUndefined();
        expect(secondDemoBand([band('real')])).toBeUndefined();
    });
});
