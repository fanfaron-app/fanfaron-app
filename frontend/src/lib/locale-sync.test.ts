import { beforeEach, describe, expect, it, vi } from 'vitest';

const runtime = vi.hoisted(() => ({ locale: 'en' }));

vi.mock('#lib/api.ts', () => ({
    apiFetch: vi.fn(async () => new Response(null, { status: 200 })),
}));
vi.mock('#lib/offline/guard.ts', () => ({
    blockedOffline: vi.fn(() => false),
}));
vi.mock('#lib/close-on-back.svelte.ts', () => ({
    overlaysSettled: vi.fn(async () => {}),
}));
vi.mock('#lib/toast.ts', () => ({ toaster: { error: vi.fn() } }));
vi.mock('#lib/paraglide/messages.js', () => ({
    profile_failedToSave: () => 'Failed to save',
}));
vi.mock('#lib/paraglide/runtime.js', () => ({
    getLocale: () => runtime.locale,
    isLocale: (value: unknown) => value === 'en' || value === 'fr',
    setLocale: vi.fn((locale: string) => {
        runtime.locale = locale;
    }),
}));

import { apiFetch } from '#lib/api.ts';
import { overlaysSettled } from '#lib/close-on-back.svelte.ts';
import { chooseLocale, resetLocaleSync, syncLocale } from '#lib/locale-sync.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import { toaster } from '#lib/toast.ts';

const reload = vi.fn();

beforeEach(() => {
    runtime.locale = 'en';
    resetLocaleSync();
    const session = new Map<string, string>();
    vi.stubGlobal('sessionStorage', {
        getItem: (key: string) => session.get(key) ?? null,
        setItem: (key: string, value: string) => session.set(key, value),
        removeItem: (key: string) => session.delete(key),
    });
    vi.mocked(apiFetch).mockClear();
    vi.mocked(blockedOffline).mockReturnValue(false);
    vi.mocked(toaster.error).mockClear();
    reload.mockClear();
    vi.stubGlobal('location', { reload });
});

/** The language sent to the account, or undefined when nothing was sent. */
function saved(): string | undefined {
    const init = vi.mocked(apiFetch).mock.calls[0]?.[1];
    return init ? JSON.parse(String(init.body)).locale : undefined;
}

describe('syncLocale', () => {
    it('saves the language shown when the account has none', () => {
        runtime.locale = 'fr';
        syncLocale(null);
        expect(saved()).toBe('fr');
    });

    it("switches the device to the account's language without reloading", () => {
        syncLocale('fr');
        expect(runtime.locale).toBe('fr');
        expect(reload).not.toHaveBeenCalled();
        expect(saved()).toBeUndefined();
    });

    it('does nothing when both already agree', () => {
        syncLocale('en');
        expect(saved()).toBeUndefined();
    });

    it('ignores a language the app does not have', () => {
        syncLocale('de');
        expect(runtime.locale).toBe('en');
        expect(saved()).toBeUndefined();
    });

    it('keeps a language picked just before signing in', async () => {
        await chooseLocale('fr', false);
        syncLocale('en');
        expect(runtime.locale).toBe('fr');
        expect(saved()).toBe('fr');
    });

    it('runs once per account signed in', () => {
        syncLocale(null);
        syncLocale(null);
        expect(apiFetch).toHaveBeenCalledOnce();
        resetLocaleSync();
        syncLocale(null);
        expect(apiFetch).toHaveBeenCalledTimes(2);
    });

    it('survives a server out of reach', () => {
        vi.mocked(apiFetch).mockRejectedValueOnce(new TypeError('offline'));
        expect(() => syncLocale(null)).not.toThrow();
    });
});

describe('chooseLocale', () => {
    it('keeps the choice on the account when signed in', async () => {
        expect(await chooseLocale('fr', true)).toBe(true);
        expect(saved()).toBe('fr');
        expect(runtime.locale).toBe('fr');
        expect(reload).toHaveBeenCalledOnce();
    });

    it('only switches the device when signed out', async () => {
        await chooseLocale('fr', false);
        expect(saved()).toBeUndefined();
        expect(reload).toHaveBeenCalledOnce();
    });

    it('reloads only once the closed sheet has left the history', async () => {
        // Going back over the sheet's entry would cancel a reload under way.
        let settle = () => {};
        vi.mocked(overlaysSettled).mockReturnValueOnce(
            new Promise<void>((resolve) => {
                settle = resolve;
            }),
        );
        const choosing = chooseLocale('fr', false);
        await Promise.resolve();
        expect(reload).not.toHaveBeenCalled();
        settle();
        await choosing;
        expect(reload).toHaveBeenCalledOnce();
    });

    it('refuses to switch offline when signed in', async () => {
        vi.mocked(blockedOffline).mockReturnValue(true);
        expect(await chooseLocale('fr', true)).toBe(false);
        expect(runtime.locale).toBe('en');
        expect(reload).not.toHaveBeenCalled();
    });

    it('does not switch when the account refuses the language', async () => {
        vi.mocked(apiFetch).mockResolvedValueOnce(
            new Response(null, { status: 500 }),
        );
        expect(await chooseLocale('fr', true)).toBe(false);
        expect(runtime.locale).toBe('en');
        expect(toaster.error).toHaveBeenCalledOnce();
        expect(reload).not.toHaveBeenCalled();
    });
});
