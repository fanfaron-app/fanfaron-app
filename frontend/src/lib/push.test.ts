import { beforeEach, describe, expect, it, vi } from 'vitest';

type Permission = { receive: string };

const plugin = vi.hoisted(() => ({
    listeners: new Map<string, (event: { value: string }) => unknown>(),
    addListener: vi.fn(),
    register: vi.fn(async () => {}),
    unregister: vi.fn(async () => {}),
    checkPermissions: vi.fn(
        async (): Promise<Permission> => ({
            receive: 'granted',
        }),
    ),
    requestPermissions: vi.fn(
        async (): Promise<Permission> => ({
            receive: 'granted',
        }),
    ),
}));
const apiFetch = vi.hoisted(() =>
    vi.fn(
        async (_path: string, _init?: RequestInit) =>
            new Response(null, { status: 200 }),
    ),
);

vi.mock('@capacitor/core', () => ({
    Capacitor: {
        isNativePlatform: () => true,
        getPlatform: () => 'android',
    },
}));
vi.mock('@capacitor/push-notifications', () => ({
    PushNotifications: plugin,
}));
vi.mock('#lib/api.ts', () => ({ apiFetch }));

/** A fresh copy of the module, as after an app start. */
async function freshPush() {
    vi.resetModules();
    return await import('#lib/push.ts');
}

/** Hand a token to the app, as FCM does after register() or a refresh. */
async function tokenArrives(token: string): Promise<void> {
    await plugin.listeners.get('registration')?.({ value: token });
}

/** The request bodies sent to the subscription endpoint with a method. */
function bodiesSent(method: string): unknown[] {
    return apiFetch.mock.calls
        .filter(([, init]) => init?.method === method)
        .map(([, init]) => JSON.parse(String(init?.body)));
}

beforeEach(() => {
    plugin.listeners.clear();
    plugin.addListener.mockReset();
    plugin.addListener.mockImplementation(async (name, listener) => {
        plugin.listeners.set(name, listener);
    });
    plugin.register.mockClear();
    plugin.unregister.mockClear();
    plugin.checkPermissions.mockReset();
    plugin.checkPermissions.mockResolvedValue({ receive: 'granted' });
    plugin.requestPermissions.mockReset();
    plugin.requestPermissions.mockResolvedValue({ receive: 'granted' });
    apiFetch.mockClear();
});

describe('registerPush', () => {
    it('sends the token once while the same user moves between pages', async () => {
        const { registerPush } = await freshPush();

        await registerPush('alice');
        await tokenArrives('token');
        await registerPush('alice');

        expect(plugin.register).toHaveBeenCalledOnce();
        expect(bodiesSent('POST')).toEqual([
            { transport: 'FCM', token: 'token' },
        ]);
    });

    it('sends the token again for another user, with the same listeners', async () => {
        const { registerPush } = await freshPush();

        await registerPush('alice');
        await tokenArrives('token');
        await registerPush('bob');
        await tokenArrives('token');

        expect(bodiesSent('POST')).toHaveLength(2);
        expect(plugin.addListener).toHaveBeenCalledTimes(2);
    });

    it('tries again on the next page after the server failed', async () => {
        const { registerPush } = await freshPush();
        apiFetch.mockResolvedValueOnce(new Response(null, { status: 500 }));

        await registerPush('alice');
        await tokenArrives('token');
        await registerPush('alice');
        await tokenArrives('token');
        await registerPush('alice');

        expect(plugin.register).toHaveBeenCalledTimes(2);
        expect(bodiesSent('POST')).toHaveLength(2);
    });

    it('sends a refreshed token', async () => {
        const { registerPush } = await freshPush();

        await registerPush('alice');
        await tokenArrives('first');
        await tokenArrives('second');

        expect(bodiesSent('POST')).toEqual([
            { transport: 'FCM', token: 'first' },
            { transport: 'FCM', token: 'second' },
        ]);
    });

    it('asks for the permission once, and registers once it is granted', async () => {
        const { registerPush } = await freshPush();
        plugin.checkPermissions.mockResolvedValue({ receive: 'prompt' });
        plugin.requestPermissions.mockResolvedValue({
            receive: 'prompt-with-rationale',
        });

        await registerPush('alice');
        await registerPush('alice');
        expect(plugin.requestPermissions).toHaveBeenCalledOnce();
        expect(plugin.register).not.toHaveBeenCalled();

        plugin.checkPermissions.mockResolvedValue({ receive: 'granted' });
        await registerPush('alice');
        expect(plugin.register).toHaveBeenCalledOnce();
    });
});

describe('unsubscribePush', () => {
    it('removes the device token from the server, even after a failed POST', async () => {
        const { registerPush, unsubscribePush } = await freshPush();
        apiFetch.mockResolvedValueOnce(new Response(null, { status: 500 }));

        await registerPush('alice');
        await tokenArrives('token');
        await unsubscribePush();

        expect(bodiesSent('DELETE')).toEqual([{ token: 'token' }]);
    });

    it('waits for the POST under way before removing the token', async () => {
        const { registerPush, unsubscribePush } = await freshPush();
        let answer = (_response: Response) => {};
        apiFetch.mockImplementationOnce(
            () => new Promise((resolve) => (answer = resolve)),
        );

        await registerPush('alice');
        const sent = tokenArrives('token');
        await vi.waitFor(() => expect(apiFetch).toHaveBeenCalled());
        const removed = unsubscribePush();
        answer(new Response(null, { status: 200 }));
        await Promise.all([sent, removed]);

        expect(apiFetch.mock.calls.map(([, init]) => init?.method)).toEqual([
            'POST',
            'DELETE',
        ]);
    });

    it('does not wait for a registration that never ends', async () => {
        const { registerPush, unsubscribePush } = await freshPush();
        plugin.register.mockImplementationOnce(() => new Promise(() => {}));

        void registerPush('alice');
        await vi.waitFor(() => expect(plugin.register).toHaveBeenCalled());

        await expect(unsubscribePush()).resolves.toBeUndefined();
    });

    it('sends nothing when the device has no token', async () => {
        const { unsubscribePush } = await freshPush();

        await unsubscribePush();

        expect(apiFetch).not.toHaveBeenCalled();
    });
});

describe('forgetPush', () => {
    it('deletes the token on the device and stops sending it', async () => {
        const { forgetPush, registerPush } = await freshPush();

        await registerPush('alice');
        await forgetPush();
        await tokenArrives('token');

        expect(plugin.unregister).toHaveBeenCalledOnce();
        expect(apiFetch).not.toHaveBeenCalled();
    });

    it('makes a new registration wait until the token is deleted', async () => {
        const { forgetPush, registerPush } = await freshPush();
        let deleted = () => {};
        plugin.unregister.mockImplementationOnce(
            () => new Promise<void>((resolve) => (deleted = resolve)),
        );

        const forgotten = forgetPush();
        const registered = registerPush('alice');
        await vi.waitFor(() => expect(plugin.unregister).toHaveBeenCalled());
        expect(plugin.register).not.toHaveBeenCalled();

        deleted();
        await Promise.all([forgotten, registered]);
        expect(plugin.register).toHaveBeenCalledOnce();
    });

    it('lets the same user register again after signing back in', async () => {
        const { forgetPush, registerPush } = await freshPush();

        await registerPush('alice');
        await tokenArrives('token');
        await forgetPush();
        await registerPush('alice');
        await tokenArrives('new-token');

        expect(bodiesSent('POST')).toEqual([
            { transport: 'FCM', token: 'token' },
            { transport: 'FCM', token: 'new-token' },
        ]);
    });
});
