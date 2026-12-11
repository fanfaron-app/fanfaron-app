import { Capacitor } from '@capacitor/core';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { clientPlatform, setClientHeaders } from '#lib/client-version.ts';

vi.mock('$app/env', () => ({ version: '1795123281441' }));
const getInfo = vi.hoisted(() => vi.fn(async () => ({ build: '29875540' })));
vi.mock('@capacitor/app', () => ({ App: { getInfo } }));

afterEach(() => {
    vi.restoreAllMocks();
    vi.unstubAllGlobals();
});

/** Pretend the browser runs the app installed, or not. */
function installed(standalone: boolean): void {
    vi.stubGlobal(
        'matchMedia',
        vi.fn(() => ({ matches: standalone })),
    );
}

describe('clientPlatform', () => {
    it('tells an installed web app from a browser tab', () => {
        installed(true);
        expect(clientPlatform()).toBe('pwa');
        installed(false);
        expect(clientPlatform()).toBe('web');
    });

    it('says web where there is no matchMedia', () => {
        expect(clientPlatform()).toBe('web');
    });

    it('gives the native platform as Capacitor names it', () => {
        vi.spyOn(Capacitor, 'getPlatform').mockReturnValue('android');
        expect(clientPlatform()).toBe('android');
    });
});

describe('setClientHeaders', () => {
    it('sends the build and the platform on the web', async () => {
        const headers = new Headers();
        await setClientHeaders(headers);
        expect(headers.get('X-Client-Build')).toBe('1795123281441');
        expect(headers.get('X-Client-Platform')).toBe('web');
        expect(headers.has('X-Client-Native')).toBe(false);
    });

    it('adds the build of the native app on a phone', async () => {
        vi.spyOn(Capacitor, 'getPlatform').mockReturnValue('android');
        vi.spyOn(Capacitor, 'isNativePlatform').mockReturnValue(true);
        const headers = new Headers();
        await setClientHeaders(headers);
        expect(headers.get('X-Client-Platform')).toBe('android');
        expect(headers.get('X-Client-Native')).toBe('29875540');
    });

    it('gives up on a native app that does not answer', async () => {
        vi.resetModules();
        vi.useFakeTimers();
        getInfo.mockClear();
        getInfo.mockReturnValueOnce(new Promise(() => {}));
        vi.spyOn(Capacitor, 'isNativePlatform').mockReturnValue(true);
        const fresh = await import('#lib/client-version.ts');
        const headers = new Headers();
        const sent = fresh.setClientHeaders(headers);
        await vi.advanceTimersByTimeAsync(1000);
        await sent;
        expect(getInfo).toHaveBeenCalledOnce();
        expect(headers.has('X-Client-Native')).toBe(false);
        vi.useRealTimers();
    });
});
