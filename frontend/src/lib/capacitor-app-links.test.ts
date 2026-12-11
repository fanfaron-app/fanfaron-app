import { beforeEach, describe, expect, it, vi } from 'vitest';
import { appLinkPath, setupAppLinks } from '#lib/capacitor-app-links.ts';
import { goto } from '$app/navigation';

const app = vi.hoisted(() => ({
    listeners: [] as ((event: { url: string }) => void)[],
}));

vi.mock('@capacitor/core', () => ({
    Capacitor: { isNativePlatform: () => true },
}));
vi.mock('@capacitor/app', () => ({
    App: {
        addListener: (
            _name: string,
            listener: (event: { url: string }) => void,
        ) => {
            app.listeners.push(listener);
        },
    },
}));
vi.mock('#lib/api.ts', () => ({ API_BASE: 'https://fanfaron.app' }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(async () => {}) }));

describe('appLinkPath', () => {
    it('keeps the path, query and fragment of a link to the site', () => {
        expect(
            appLinkPath(
                'https://fanfaron.app/fanfare/turbo/events?filter=all#today',
                'https://fanfaron.app',
            ),
        ).toBe('/fanfare/turbo/events?filter=all#today');
    });

    it.each([
        ['another site', 'https://example.com/e/abc'],
        ['another subdomain', 'https://dev.fanfaron.app/e/abc'],
        ['plain http', 'http://fanfaron.app/e/abc'],
        ['not a URL', 'e/abc'],
    ])('refuses %s', (_case, url) => {
        expect(appLinkPath(url, 'https://fanfaron.app')).toBeNull();
    });

    it('refuses everything when the app has no site, as on the web', () => {
        expect(appLinkPath('https://fanfaron.app/e/abc', '')).toBeNull();
    });
});

describe('setupAppLinks', () => {
    beforeEach(() => {
        vi.mocked(goto).mockClear();
    });

    it('opens the links to the site that Android hands over', async () => {
        await setupAppLinks();

        app.listeners[0]({ url: 'https://fanfaron.app/join/token' });
        app.listeners[0]({ url: 'https://example.com/e/abc' });
        expect(goto).toHaveBeenCalledOnce();
        expect(goto).toHaveBeenCalledWith('/join/token');
    });
});
