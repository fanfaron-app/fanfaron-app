import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch, isGatewayFailure, ServerDownError } from '#lib/api.ts';
import { readLegacyResponse } from '#lib/offline/legacy.ts';
import {
    confirmConnected,
    reportAnswered,
    setClientOutdated,
    setReachable,
} from '#lib/stores/network.ts';

vi.mock('#lib/session-id.ts', () => ({ getSessionId: async () => null }));
vi.mock('#lib/offline/legacy.ts', () => ({
    answeredByServer: vi.fn(),
    readLegacyResponse: vi.fn(async () => null),
}));
// The real store would carry "unreachable" from one test to the next.
vi.mock('#lib/stores/network.ts', () => ({
    confirmConnected: vi.fn(),
    connectivityEpoch: () => 0,
    reportAnswered: vi.fn(),
    setClientOutdated: vi.fn(),
    setMaintenance: vi.fn(),
    setReachable: vi.fn(),
}));

describe('apiFetch with no network', () => {
    beforeEach(() => {
        vi.clearAllMocks();
    });
    afterEach(() => {
        vi.unstubAllGlobals();
    });

    it('fails a read, and reports the server out of reach', async () => {
        const lost = new TypeError('Failed to fetch');
        vi.stubGlobal('fetch', vi.fn().mockRejectedValue(lost));

        await expect(apiFetch('/api/events')).rejects.toBe(lost);
        expect(setReachable).toHaveBeenCalledWith(false);
    });

    it('answers a read of a library an older version kept', async () => {
        vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError()));
        vi.mocked(readLegacyResponse).mockResolvedValueOnce(Response.json([]));

        const response = await apiFetch('/api/fanfare/brass/pieces/p1');

        expect(readLegacyResponse).toHaveBeenCalledWith(
            '/api/fanfare/brass/pieces/p1',
        );
        expect(response.ok).toBe(true);
    });

    it('never answers a write from what an older version kept', async () => {
        vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new TypeError()));

        await expect(
            apiFetch('/api/fanfare/brass/pieces', { method: 'POST' }),
        ).rejects.toBeInstanceOf(TypeError);
        expect(readLegacyResponse).not.toHaveBeenCalled();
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

    it('fails a read like a lost network, and reports the server down', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(badGateway()));

        await expect(apiFetch('/api/events')).rejects.toThrow(ServerDownError);
        expect(confirmConnected).toHaveBeenCalledWith(0);
        expect(setReachable).toHaveBeenCalledWith(false);
        expect(reportAnswered).not.toHaveBeenCalled();
    });

    it('fails a write like a lost network', async () => {
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(badGateway()));

        await expect(
            apiFetch('/api/events', { method: 'POST' }),
        ).rejects.toThrow(ServerDownError);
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
        expect(reportAnswered).toHaveBeenCalled();
        expect(setReachable).not.toHaveBeenCalledWith(false);
    });

    it('counts the device connected before it asks the probe', async () => {
        // The probe skips a device that counts as disconnected: asked first,
        // it would wait for its next turn, up to 30 s.
        vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({})));

        await apiFetch('/api/events');

        const [connected] =
            vi.mocked(confirmConnected).mock.invocationCallOrder;
        const [answered] = vi.mocked(reportAnswered).mock.invocationCallOrder;
        expect(connected).toBeLessThan(answered);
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

describe('apiFetch for a request static/boot.js preloaded', () => {
    const ORIGIN = 'https://fanfaron.test';

    /** A page whose head preloads these addresses. */
    function page(...preloaded: string[]) {
        vi.stubGlobal('location', { origin: ORIGIN });
        vi.stubGlobal('document', {
            baseURI: `${ORIGIN}/`,
            querySelectorAll: () =>
                preloaded.map((path) => ({ href: `${ORIGIN}${path}` })),
        });
        const fetch = vi.fn(async () => Response.json({}));
        vi.stubGlobal('fetch', fetch);
        return fetch;
    }

    /** The options of each fetch. */
    function sent(fetch: ReturnType<typeof page>) {
        return fetch.mock.calls.map(
            (call) => (call as unknown[])[1] as RequestInit,
        );
    }

    afterEach(() => {
        vi.unstubAllGlobals();
        vi.restoreAllMocks();
    });

    it('sends the first request bare, so that every browser hands over the preload', async () => {
        const fetch = page('/api/config');

        await apiFetch('/api/config');
        await apiFetch('/api/config');

        const [first, second] = sent(fetch);
        expect(first.mode).toBe('no-cors');
        expect(first.headers).toBeUndefined();
        expect(first.credentials).toBe('include');
        expect(second.mode).toBeUndefined();
        expect(new Headers(second.headers).has('X-Client-Build')).toBe(true);
    });

    it('sends a request nothing preloaded as usual', async () => {
        const fetch = page('/api/config');

        await apiFetch('/api/auth/me');

        expect(sent(fetch)[0].mode).toBeUndefined();
    });

    it('sends a request long after the start as usual', async () => {
        const fetch = page('/api/late');
        vi.spyOn(performance, 'now').mockReturnValue(60_000);

        await apiFetch('/api/late');

        expect(sent(fetch)[0].mode).toBeUndefined();
    });

    it('sends a request with options of its own as usual', async () => {
        const fetch = page('/api/auth/me');

        await apiFetch('/api/auth/me', { method: 'DELETE' });

        expect(sent(fetch)[0].mode).toBeUndefined();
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
