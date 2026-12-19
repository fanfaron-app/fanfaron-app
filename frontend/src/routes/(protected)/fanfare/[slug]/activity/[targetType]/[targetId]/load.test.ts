import type { Writable } from 'svelte/store';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { auth, userFanfares } from '#lib/stores/auth.ts';
import { load } from './+page';

vi.mock('#lib/stores/auth.ts', async () => {
    const { writable } = await import('svelte/store');
    return { auth: { check: vi.fn() }, userFanfares: writable([]) };
});

const bands = userFanfares as unknown as Writable<object[]>;
const params = { slug: 'brass', targetType: 'invitation', targetId: 'brass' };
const url = new URL('https://fanfaron.app/fanfare/brass/activity');
const invited = [{ slug: 'brass', is_pending: false, board_invitation: {} }];

describe('the invitation of the feed', () => {
    beforeEach(() => {
        bands.set([]);
        vi.mocked(auth.check).mockReset();
    });

    it('opens at once from the bands the app holds', async () => {
        bands.set(invited);
        vi.mocked(auth.check).mockResolvedValue(true);
        const data = await load({ params, url });
        expect(data).toMatchObject({ kind: 'invitation', slug: 'brass' });
        expect(auth.check).toHaveBeenCalledTimes(1);
    });

    it('asks the server for an invitation newer than the bands held', async () => {
        // A notification tells of it before the app has heard of it.
        vi.mocked(auth.check).mockImplementation(async (force) => {
            if (force) bands.set(invited);
            return true;
        });
        const data = await load({ params, url });
        expect(data).toMatchObject({ kind: 'invitation', slug: 'brass' });
        expect(auth.check).toHaveBeenLastCalledWith(true);
    });

    it('goes back to the feed once the invitation is gone', async () => {
        vi.mocked(auth.check).mockResolvedValue(true);
        await expect(load({ params, url })).rejects.toMatchObject({
            status: 302,
            location: '/fanfare/brass/activity',
        });
    });
});
