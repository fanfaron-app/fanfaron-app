import { get } from 'svelte/store';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { apiFetch } from '#lib/api.ts';
import { resetLocaleSync, syncLocale } from '#lib/locale-sync.ts';
import { clearCache } from '#lib/offline/cache.ts';
import { loadProfile, saveProfile } from '#lib/offline/profile.ts';
import { queryClient } from '#lib/query.ts';
import type { Fanfare, User } from '#lib/stores/auth.ts';
import { goto } from '$app/navigation';

vi.mock('#lib/api.ts', () => ({
    apiFetch: vi.fn(),
    setUnauthorizedHandler: vi.fn(),
    setBandReadOnlyHandler: vi.fn(),
}));
vi.mock('#lib/offline/profile.ts', () => ({
    loadProfile: vi.fn(),
    saveProfile: vi.fn(),
    clearProfile: vi.fn(),
}));
vi.mock('#lib/offline/identity.ts', () => ({
    setCacheIdentity: vi.fn(),
    sessionCheckStarted: vi.fn(),
    sessionCheckEnded: vi.fn(),
}));
vi.mock('#lib/offline/cache.ts', () => ({ clearCache: vi.fn() }));
vi.mock('#lib/offline/guard.ts', () => ({ blockedOffline: vi.fn() }));
vi.mock('#lib/locale-sync.ts', () => ({
    syncLocale: vi.fn(),
    resetLocaleSync: vi.fn(),
}));
vi.mock('#lib/timezone-sync.ts', () => ({
    syncTimeZone: vi.fn(),
    resetTimeZoneSync: vi.fn(),
}));
vi.mock('#lib/push.ts', () => ({
    forgetPush: vi.fn(),
    unsubscribePush: vi.fn(),
}));
vi.mock('#lib/query.ts', () => ({ queryClient: { clear: vi.fn() } }));
vi.mock('#lib/return-path.ts', () => ({
    forgetReturnPath: vi.fn(),
    noteSignedIn: vi.fn(),
    rememberSessionEnd: vi.fn(),
}));
vi.mock('#lib/session-id.ts', () => ({ clearSessionId: vi.fn() }));
vi.mock('#lib/invitation.ts', () => ({ signInHref: () => '/' }));
vi.mock('$app/navigation', () => ({ goto: vi.fn() }));
vi.mock('$app/state', () => ({ navigating: { to: null } }));

/** A user with the given id. */
function user(id: string): User {
    return { id, name: `User ${id}`, locale: null } as User;
}

/** A band the user plays in. */
function band(slug: string): Fanfare {
    return { slug, is_pending: false, is_demo: false } as Fanfare;
}

/** A /api/auth/me answer for the user with the given id. */
function me(id: string): Response {
    return Response.json({ user: user(id), fanfares: [band(`band-${id}`)] });
}

/** A promise and the function that settles it. */
function deferred<T>() {
    let resolve!: (value: T) => void;
    let reject!: (reason: unknown) => void;
    const promise = new Promise<T>((res, rej) => {
        resolve = res;
        reject = rej;
    });
    return { promise, resolve, reject };
}

/** A fresh auth store: it keeps its state at module level. */
async function freshAuth() {
    vi.resetModules();
    return (await import('#lib/stores/auth.ts')).auth;
}

/** Let the pending promises run. */
function settle(): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, 0));
}

beforeEach(() => {
    vi.clearAllMocks();
    vi.mocked(loadProfile).mockResolvedValue(null);
});

describe('auth.check', () => {
    it('opens at once from the profile kept on the device', async () => {
        vi.mocked(loadProfile).mockResolvedValue({
            user: user('a'),
            fanfares: [band('a-band')],
        });
        const answer = deferred<Response>();
        vi.mocked(apiFetch).mockReturnValue(answer.promise);
        const auth = await freshAuth();

        expect(await auth.check()).toBe(true);
        expect(get(auth).user?.id).toBe('a');
        expect(get(auth).fanfares).toEqual([band('a-band')]);

        answer.resolve(me('a'));
        await settle();
        expect(get(auth).fanfares).toEqual([band('band-a')]);
        expect(saveProfile).toHaveBeenCalledWith(user('a'), [band('band-a')]);
    });

    it('waits for the server without a profile', async () => {
        const answer = deferred<Response>();
        vi.mocked(apiFetch).mockReturnValue(answer.promise);
        const auth = await freshAuth();

        let result: boolean | undefined;
        void auth.check().then((value) => {
            result = value;
        });
        await settle();
        expect(result).toBeUndefined();

        answer.resolve(me('a'));
        await settle();
        expect(result).toBe(true);
        expect(get(auth).user?.id).toBe('a');
    });

    it('asks the server once for checks made at the same time', async () => {
        vi.mocked(apiFetch).mockResolvedValue(me('a'));
        const auth = await freshAuth();

        const results = await Promise.all([auth.check(), auth.check()]);

        expect(results).toEqual([true, true]);
        expect(apiFetch).toHaveBeenCalledOnce();
    });

    it('asks the server once on a start from the profile', async () => {
        vi.mocked(loadProfile).mockResolvedValue({
            user: user('a'),
            fanfares: [],
        });
        vi.mocked(apiFetch).mockResolvedValue(me('a'));
        const auth = await freshAuth();

        await Promise.all([auth.check(), auth.check()]);
        await settle();

        expect(apiFetch).toHaveBeenCalledOnce();
    });

    it('keeps the answer of a forced check over an older one', async () => {
        const first = deferred<Response>();
        const second = deferred<Response>();
        vi.mocked(apiFetch)
            .mockReturnValueOnce(first.promise)
            .mockReturnValueOnce(second.promise);
        const auth = await freshAuth();

        const before = auth.check();
        // The first request leaves once the device has no profile.
        await settle();
        const after = auth.check(true);
        second.resolve(me('a'));
        await after;
        first.resolve(
            Response.json({ user: user('a'), fanfares: [band('old')] }),
        );
        await before;

        expect(apiFetch).toHaveBeenCalledTimes(2);
        expect(get(auth).fanfares).toEqual([band('band-a')]);
    });

    it('keeps the caller options when it waits for the server', async () => {
        vi.mocked(apiFetch).mockResolvedValue(me('a'));
        const auth = await freshAuth();

        await auth.check(false, { stayOnUnauthorized: true });

        expect(apiFetch).toHaveBeenCalledWith('/api/auth/me', undefined, {
            stayOnUnauthorized: true,
        });
    });

    it('leaves on a 401 after a start from the profile', async () => {
        vi.mocked(loadProfile).mockResolvedValue({
            user: user('a'),
            fanfares: [],
        });
        vi.mocked(apiFetch).mockResolvedValue(
            new Response(null, { status: 401 }),
        );
        const auth = await freshAuth();

        await auth.check(false, { stayOnUnauthorized: true });
        await settle();

        // The options decide whether apiFetch leaves the page on a 401.
        expect(apiFetch).toHaveBeenCalledWith('/api/auth/me', undefined, {});
        expect(get(auth).user).toBeNull();
    });

    it('keeps the profile when the server is out of reach', async () => {
        vi.mocked(loadProfile).mockResolvedValue({
            user: user('a'),
            fanfares: [band('a-band')],
        });
        vi.mocked(apiFetch).mockRejectedValue(new TypeError('offline'));
        const auth = await freshAuth();

        expect(await auth.check()).toBe(true);
        await settle();

        expect(get(auth).user?.id).toBe('a');
    });

    it('drops the data of the previous user when another signed in', async () => {
        vi.mocked(loadProfile).mockResolvedValue({
            user: user('a'),
            fanfares: [band('a-band')],
        });
        vi.mocked(apiFetch).mockResolvedValue(me('b'));
        const auth = await freshAuth();

        await auth.check();
        await settle();

        expect(get(auth).user?.id).toBe('b');
        expect(clearCache).toHaveBeenCalledOnce();
        expect(queryClient.clear).toHaveBeenCalledOnce();
        expect(goto).toHaveBeenCalledWith('/fanfare/band-b/activity');
        // The language of the new user is applied, not kept from the previous.
        expect(resetLocaleSync).toHaveBeenCalledBefore(vi.mocked(syncLocale));
    });

    it('keeps the data when the same user is confirmed', async () => {
        vi.mocked(loadProfile).mockResolvedValue({
            user: user('a'),
            fanfares: [],
        });
        vi.mocked(apiFetch).mockResolvedValue(me('a'));
        const auth = await freshAuth();

        await auth.check();
        await settle();

        expect(clearCache).not.toHaveBeenCalled();
        expect(goto).not.toHaveBeenCalled();
    });
});

describe('auth.confirmed', () => {
    it('waits for the server after a start from the profile', async () => {
        vi.mocked(loadProfile).mockResolvedValue({
            user: user('a'),
            fanfares: [],
        });
        const answer = deferred<Response>();
        vi.mocked(apiFetch).mockReturnValue(answer.promise);
        const auth = await freshAuth();

        let confirmed = false;
        void auth.confirmed().then(() => {
            confirmed = true;
        });
        await settle();
        expect(confirmed).toBe(false);

        answer.resolve(
            Response.json({
                user: { ...user('a'), name: 'New' },
                fanfares: [],
            }),
        );
        await settle();
        expect(confirmed).toBe(true);
        expect(get(auth).user?.name).toBe('New');
        expect(apiFetch).toHaveBeenCalledOnce();
    });

    it('resolves once the server is out of reach', async () => {
        vi.mocked(loadProfile).mockResolvedValue({
            user: user('a'),
            fanfares: [],
        });
        vi.mocked(apiFetch).mockRejectedValue(new TypeError('offline'));
        const auth = await freshAuth();

        await auth.confirmed();

        expect(get(auth).user?.id).toBe('a');
    });

    it('asks nothing more once the server answered', async () => {
        vi.mocked(apiFetch).mockResolvedValue(me('a'));
        const auth = await freshAuth();
        await auth.check();

        await auth.confirmed();

        expect(apiFetch).toHaveBeenCalledOnce();
    });
});
