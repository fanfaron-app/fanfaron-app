import { describe, expect, it, vi } from 'vitest';
import { refreshAccountOnResume } from '#lib/capacitor-app.ts';
import { auth } from '#lib/stores/auth.ts';
import { badges } from '#lib/stores/badges.ts';
import { setConnected } from '#lib/stores/network.ts';

vi.mock('#lib/stores/auth.ts', () => ({
    auth: { check: vi.fn(async () => true) },
}));
vi.mock('#lib/stores/badges.ts', () => ({ badges: { refresh: vi.fn() } }));
vi.mock('#lib/toast.ts', () => ({ toaster: { info: vi.fn() } }));
vi.mock('#lib/paraglide/messages.js', () => ({}));

describe('refreshAccountOnResume', () => {
    it('reads the account and the badges at most once per 30 seconds', async () => {
        await refreshAccountOnResume(100_000);
        await refreshAccountOnResume(110_000);
        expect(auth.check).toHaveBeenCalledOnce();
        expect(auth.check).toHaveBeenCalledWith(true);
        expect(badges.refresh).toHaveBeenCalledOnce();
        await refreshAccountOnResume(131_000);
        expect(auth.check).toHaveBeenCalledTimes(2);
    });

    it('tries again on the next return when it read nothing offline', async () => {
        vi.mocked(auth.check).mockClear();
        setConnected(false);
        await refreshAccountOnResume(500_000);
        await refreshAccountOnResume(505_000);
        expect(auth.check).toHaveBeenCalledTimes(2);
        setConnected(true);
    });
});
