import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch, isGatewayFailure, ServerDownError } from '#lib/api.ts';
import { readResponse, writeResponse } from '#lib/offline/cache.ts';
import {
    confirmConnected,
    setClientOutdated,
    setReachable,
} from '#lib/stores/network.ts';

vi.mock('#lib/offline/cache.ts', async (importOriginal) => ({
    ...(await importOriginal<typeof import('#lib/offline/cache.ts')>()),
    readResponse: vi.fn(async () => ({
        body: '[]',
        contentType: 'application/json',
        cachedAt: 0,
    })),
    writeResponse: vi.fn(async () => {}),
}));
vi.mock('#lib/session-id.ts', () => ({ getSessionId: async () => null }));
vi.mock('#lib/offline/identity.ts', () => ({
    requestOwner: vi.fn(async () => ({ id: 'ann', clears: 0 })),
}));
// The real store would carry "unreachable" from one test to the next.
vi.mock('#lib/stores/network.ts', () => ({
    confirmConnected: vi.fn(),
    connectivityEpoch: () => 0,
    setClientOutdated: vi.fn(),
    setMaintenance: vi.fn(),
    setReachable: vi.fn(),
}));

/** Let the cache write that apiFetch starts without waiting for it to finish. */
function settled(): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve));
}

describe('apiFetch offline cache', () => {
    afterEach(() => {
        vi.unstubAllGlobals();
        vi.mocked(readResponse).mockClear();
        vi.mocked(writeResponse).mockClear();
    });

    it('answers from the cache when the server cannot be reached', async () => {
        vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError()));

        const response = await apiFetch('/api/events');

        expect(readResponse).toHaveBeenCalledWith('/api/events');
        expect(response.ok).toBe(true);
    });

    it('never answers the public config from the cache', async () => {
        // A stale copy once said SMS login was off after it was switched on.
        vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError()));

        await expect(apiFetch('/api/config')).rejects.toThrow(TypeError);
        expect(readResponse).not.toHaveBeenCalled();
    });

    it('stores what it fetched for later', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json([])));

        await apiFetch('/api/events');
        await settled();

        expect(writeResponse).toHaveBeenCalledWith(
            '/api/events',
            '[]',
            'application/json',
            expect.any(Promise),
        );
        // The cache owner is taken when the request is sent.
        expect(await vi.mocked(writeResponse).mock.calls[0][3]).toEqual({
            id: 'ann',
            clears: 0,
        });
    });

    it.each([
        '/api/auth/events?filter=upcoming&limit=20',
        '/api/auth/announcements',
        '/api/auth/pieces?limit=20&active=true',
        '/api/auth/setlists',
        '/api/auth/activity',
        '/api/auth/expenses?status=PENDING',
        '/api/auth/expenses/by-musician',
        '/api/auth/expenses/by-event?limit=20',
    ])('keeps %s, a list of the all-bands view', async (path) => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json([])));

        await apiFetch(path);
        await settled();

        expect(writeResponse).toHaveBeenCalledWith(
            path,
            '[]',
            'application/json',
            expect.any(Promise),
        );
    });

    it('answers a list of the all-bands view from the cache', async () => {
        vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError()));

        const response = await apiFetch('/api/auth/pieces');

        expect(readResponse).toHaveBeenCalledWith('/api/auth/pieces');
        expect(await response.text()).toBe('[]');
    });

    it.each([
        '/api/auth/me',
        '/api/auth/badge-counts',
        '/api/auth/profile/export',
        '/api/auth/events-of-a-new-route',
        '/api/auth/expenses/by-month',
    ])('never caches %s, which is not a list', async (path) => {
        vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError()));

        await expect(apiFetch(path)).rejects.toThrow(TypeError);
        expect(readResponse).not.toHaveBeenCalled();
    });

    it.each([
        '/api/fanfare/brass/pieces?limit=20&search=march',
        '/api/auth/pieces?search=march&limit=20',
    ])('never stores the search %s', async (path) => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json([])));

        await apiFetch(path);
        await settled();

        expect(writeResponse).not.toHaveBeenCalled();
    });

    it('never answers a search from the cache', async () => {
        // A copy stored before searches were left out is never refreshed.
        vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError()));

        await expect(apiFetch('/api/auth/pieces?search=march')).rejects.toThrow(
            TypeError,
        );
        expect(readResponse).not.toHaveBeenCalled();
    });

    it('stores a list with an empty search', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json([])));

        await apiFetch('/api/fanfare/brass/pieces?limit=6&search=');
        await settled();

        expect(writeResponse).toHaveBeenCalled();
    });

    it('never stores the public config', async () => {
        vi.stubGlobal(
            'fetch',
            vi.fn().mockResolvedValue(Response.json({ sms_enabled: true })),
        );

        await apiFetch('/api/config');
        await settled();

        expect(writeResponse).not.toHaveBeenCalled();
    });
});

/** The error page nginx sends when the server behind it is down. */
function badGateway(): Response {
    return new Response('<html><body>502 Bad Gateway</body></html>', {
        status: 502,
        headers: { 'content-type': 'text/html' },
    });
}

describe('isGatewayFailure', () => {
    it.each([
        [502, 'text/html', true],
        [502, null, true],
        [503, 'text/plain', true],
        [504, 'text/html', false],
        [503, 'application/json', false],
        [500, 'text/html', false],
        [404, 'text/html', false],
    ])('%i with %s: %s', (status, contentType, expected) => {
        const headers = new Headers();
        if (contentType) headers.set('content-type', contentType);
        expect(isGatewayFailure(status, headers)).toBe(expected);
    });
});

describe('apiFetch with a server down behind a proxy', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });
    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it('answers a read from the cache, and reports the server down', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(badGateway()));

        const response = await apiFetch('/api/events');

        expect(response.ok).toBe(true);
        expect(readResponse).toHaveBeenCalledWith('/api/events');
        expect(confirmConnected).toHaveBeenCalledWith(0);
        expect(setReachable).toHaveBeenCalledWith(false);
        expect(setReachable).not.toHaveBeenCalledWith(true);
    });

    it('fails like a lost network when nothing is cached', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(badGateway()));
        vi.mocked(readResponse).mockResolvedValueOnce(null);

        await expect(apiFetch('/api/events')).rejects.toThrow(ServerDownError);
    });

    it('fails a write like a lost network', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(badGateway()));

        await expect(
            apiFetch('/api/events', { method: 'POST' }),
        ).rejects.toThrow(ServerDownError);
        expect(readResponse).not.toHaveBeenCalled();
    });

    it('passes on a refusal from the server itself', async () => {
        // Text messages that cannot be sent for now: the server answered.
        const refusal = Response.json(
            { code: 'sms_unavailable' },
            { status: 503 },
        );
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(refusal));

        const response = await apiFetch('/api/auth/login', { method: 'POST' });

        expect(response.status).toBe(503);
        expect(setReachable).toHaveBeenCalledWith(true);
        expect(setReachable).not.toHaveBeenCalledWith(false);
    });
});

describe('apiFetch for a version the API no longer serves', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });
    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it('asks for an update on the marker', async () => {
        const refusal = Response.json(
            { code: 'client_outdated' },
            { status: 426, headers: { 'X-Client-Outdated': '1' } },
        );
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(refusal));

        const response = await apiFetch('/api/events');

        expect(response.status).toBe(426);
        expect(setClientOutdated).toHaveBeenCalledOnce();
    });

    it('does not on a 426 without the marker', async () => {
        vi.stubGlobal(
            'fetch',
            vi.fn().mockResolvedValue(new Response(null, { status: 426 })),
        );

        await apiFetch('/api/events');

        expect(setClientOutdated).not.toHaveBeenCalled();
    });
});

describe('siteUrl', () => {
    beforeEach(() => {
        vi.stubGlobal('window', { location: { origin: 'https://localhost' } });
    });

    afterEach(() => {
        vi.unstubAllGlobals();
        vi.unstubAllEnvs();
        vi.resetModules();
    });

    it('uses the address of the page on the web', async () => {
        vi.stubEnv('VITE_API_URL', '');
        vi.resetModules();
        const { siteUrl } = await import('#lib/api.ts');
        expect(siteUrl('/join/abc')).toBe('https://localhost/join/abc');
    });

    it('uses the address of the server in the app built for the phone', async () => {
        vi.stubEnv('VITE_API_URL', 'https://fanfaron.app');
        vi.resetModules();
        const { siteUrl } = await import('#lib/api.ts');
        expect(siteUrl('/join/abc')).toBe('https://fanfaron.app/join/abc');
    });
});
