import { beforeEach, describe, expect, it, vi } from 'vitest';

// No profile on the device: the first start after a sign-in.
vi.mock('./profile', () => ({ loadProfile: vi.fn(async () => null) }));

/** A fresh copy of the module, since it keeps who the user is. */
async function load() {
    return await import('./identity');
}

/** Let pending promises run, so a waiting owner reaches its wait. */
async function settle(): Promise<void> {
    for (let i = 0; i < 5; i++) await Promise.resolve();
}

/** Follow a promise, to tell whether it has resolved yet. */
function track<T>(promise: Promise<T>) {
    const state: { done: boolean; value?: T } = { done: false };
    promise.then((value) => {
        state.done = true;
        state.value = value;
    });
    return state;
}

beforeEach(() => {
    vi.resetModules();
});

describe('requestOwner', () => {
    it('waits for the session check, then gives the user', async () => {
        const identity = await load();
        identity.sessionCheckStarted();
        const owner = track(identity.requestOwner());
        await settle();
        expect(owner.done).toBe(false);
        identity.setCacheIdentity('ann');
        await settle();
        expect(owner).toEqual({ done: true, value: { id: 'ann', clears: 0 } });
    });

    it('waits for the server rather than trusting a saved profile', async () => {
        const { loadProfile } = await import('./profile');
        vi.mocked(loadProfile).mockResolvedValueOnce({
            user: { id: 'ann' },
            fanfares: [],
        } as never);
        const identity = await load();
        identity.sessionCheckStarted();
        const owner = track(identity.requestOwner());
        await settle();
        expect(owner.done).toBe(false);
        // The session belongs to someone else than the saved profile says.
        identity.setCacheIdentity('bob');
        await settle();
        expect(owner.value).toEqual({ id: 'bob', clears: 0 });
    });

    it('waits again for a user who signs in after a sign-out', async () => {
        const identity = await load();
        identity.setCacheIdentity('ann');
        identity.setCacheIdentity(null);
        identity.sessionCheckStarted();
        const owner = track(identity.requestOwner());
        await settle();
        expect(owner.done).toBe(false);
        identity.setCacheIdentity('bob');
        await settle();
        expect(owner.value).toEqual({ id: 'bob', clears: 1 });
    });

    it('drops a response when the check ends with nobody', async () => {
        const identity = await load();
        identity.sessionCheckStarted();
        const owner = track(identity.requestOwner());
        await settle();
        identity.sessionCheckEnded();
        await settle();
        expect(owner).toEqual({ done: true, value: null });
    });

    it('gives the user at once when the user is known', async () => {
        const identity = await load();
        identity.setCacheIdentity('ann');
        expect(await identity.requestOwner()).toEqual({ id: 'ann', clears: 0 });
    });

    it('drops a response when no session check is running', async () => {
        // A signed-out page: nothing will ever give a user.
        const identity = await load();
        expect(await identity.requestOwner()).toBeNull();
    });

    it('drops a response when the check finds nobody', async () => {
        const identity = await load();
        identity.sessionCheckStarted();
        const owner = track(identity.requestOwner());
        await settle();
        identity.setCacheIdentity(null);
        await settle();
        expect(owner).toEqual({ done: true, value: null });
    });

    it('drops a response when the user signs out while it is on its way', async () => {
        const identity = await load();
        identity.setCacheIdentity('ann');
        const owner = identity.requestOwner();
        identity.setCacheIdentity(null);
        identity.setCacheIdentity('bob');
        expect(await owner).toBeNull();
    });

    it('keeps reads anonymous until the user is known', async () => {
        const identity = await load();
        await identity.cacheIdentityKnown();
        expect(identity.getCacheIdentity()).toBe('anon');
    });
});

describe('cacheIdentityKnown', () => {
    /** The profile saved on the device holds this user, read when `read`
     *  resolves. */
    async function savedProfile(id: string, read?: Promise<void>) {
        const { loadProfile } = await import('./profile');
        vi.mocked(loadProfile).mockImplementation(async () => {
            await read;
            return { user: { id }, fanfares: [] } as never;
        });
        return loadProfile;
    }

    it('takes the user of the saved profile before it answers', async () => {
        await savedProfile('ann');
        const identity = await load();
        await identity.cacheIdentityKnown();
        expect(identity.getCacheIdentity()).toBe('ann');
    });

    it('reads the saved profile once for reads made at the same time', async () => {
        const loadProfile = await savedProfile('ann');
        const identity = await load();
        await Promise.all([
            identity.cacheIdentityKnown(),
            identity.cacheIdentityKnown(),
        ]);
        await identity.cacheIdentityKnown();
        expect(loadProfile).toHaveBeenCalledOnce();
    });

    it('reads no profile once the user is known', async () => {
        const loadProfile = await savedProfile('ann');
        const identity = await load();
        identity.setCacheIdentity('bob');
        await identity.cacheIdentityKnown();
        expect(loadProfile).not.toHaveBeenCalled();
    });

    it('keeps the user given while the profile was read', async () => {
        // The server's answer wins over the last user remembered.
        let open: () => void = () => {};
        await savedProfile('ann', new Promise((resolve) => (open = resolve)));
        const identity = await load();
        const known = identity.cacheIdentityKnown();
        identity.setCacheIdentity('bob');
        open();
        await known;
        expect(identity.getCacheIdentity()).toBe('bob');
    });
});
