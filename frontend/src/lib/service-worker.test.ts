import { Capacitor } from '@capacitor/core';
import * as Sentry from '@sentry/sveltekit';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { toaster } from '#lib/toast.ts';

type FakeWorker = EventTarget & { state: string };

/** A worker on its way, at `state`. */
function newWorker(state = 'installing'): FakeWorker {
    return Object.assign(new EventTarget(), { state });
}

/** A registration the tests drive by hand. */
class FakeRegistration extends EventTarget {
    active: object | null = {};
    waiting: { postMessage: (message: unknown) => void } | null = null;
    installing: FakeWorker | null = null;
    update = vi.fn(async () => {});

    /** A new worker shows up and installs. */
    deploy(): void {
        const worker = newWorker();
        this.installing = worker;
        this.dispatchEvent(new Event('updatefound'));
        this.install(worker);
    }

    /** The worker on its way finishes installing. */
    install(worker: FakeWorker): void {
        worker.state = 'installed';
        this.installing = null;
        worker.dispatchEvent(new Event('statechange'));
    }
}

/** A store the tests set by hand, the same one for every fresh module. */
const network = vi.hoisted(() => {
    /** A boolean store with a setter. */
    function store() {
        let value = false;
        const listeners = new Set<(value: boolean) => void>();
        return {
            subscribe(listener: (value: boolean) => void) {
                listeners.add(listener);
                listener(value);
                return () => listeners.delete(listener);
            },
            set(next: boolean) {
                value = next;
                for (const listener of listeners) listener(value);
            },
        };
    }
    return { offline: store(), maintenance: store() };
});
vi.mock('#lib/stores/network.ts', () => network);
vi.mock('@sentry/sveltekit', () => ({ captureException: vi.fn() }));
vi.mock('#lib/paraglide/messages.js', () => ({
    update_available: () => 'A new version is available.',
    update_reload: () => 'Reload',
}));
vi.mock('#lib/toast.ts', () => ({ toaster: { create: vi.fn() } }));

let registration: FakeRegistration;
let container: EventTarget & { register: ReturnType<typeof vi.fn> };
const reload = vi.fn();

beforeEach(() => {
    registration = new FakeRegistration();
    container = Object.assign(new EventTarget(), {
        register: vi.fn(async () => registration),
    });
    network.offline.set(false);
    network.maintenance.set(false);
    vi.stubGlobal('navigator', { serviceWorker: container });
    vi.stubGlobal(
        'document',
        Object.assign(new EventTarget(), {
            visibilityState: 'visible',
            readyState: 'complete',
        }),
    );
    vi.stubGlobal(
        'window',
        Object.assign(new EventTarget(), { location: { reload } }),
    );
});

afterEach(() => {
    vi.restoreAllMocks();
    vi.clearAllMocks();
    vi.unstubAllGlobals();
    vi.useRealTimers();
});

/** Let pending promises settle. */
function settled(): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve));
}

/** A fresh copy of the module, with its worker registered. */
async function registered() {
    vi.resetModules();
    const module = await import('#lib/service-worker.ts');
    module.registerServiceWorker();
    await settled();
    return module;
}

/** The button of the last reload offer. */
function clickReload(): void {
    vi.mocked(toaster.create).mock.lastCall?.[0].action?.onClick?.();
}

describe('the reload offer', () => {
    it('comes with each new worker, a second deployment too', async () => {
        await registered();
        registration.deploy();
        registration.deploy();
        expect(toaster.create).toHaveBeenCalledTimes(2);
    });

    it('does not come with the first install', async () => {
        registration.active = null;
        await registered();
        registration.deploy();
        expect(toaster.create).not.toHaveBeenCalled();
    });

    it('comes at once for a worker already waiting', async () => {
        registration.waiting = { postMessage: vi.fn() };
        await registered();
        expect(toaster.create).toHaveBeenCalledOnce();
    });

    it('comes for a worker found while the page loaded', async () => {
        const worker = newWorker();
        registration.installing = worker;
        await registered();
        registration.install(worker);
        expect(toaster.create).toHaveBeenCalledOnce();
    });

    it('lets the waiting worker take over, then reloads', async () => {
        await registered();
        registration.deploy();
        const waiting = { postMessage: vi.fn() };
        registration.waiting = waiting;
        clickReload();
        expect(waiting.postMessage).toHaveBeenCalledWith({
            type: 'SKIP_WAITING',
        });
        expect(reload).not.toHaveBeenCalled();
        container.dispatchEvent(new Event('controllerchange'));
        expect(reload).toHaveBeenCalledOnce();
    });

    it('does not reload when a worker takes over unasked', async () => {
        await registered();
        container.dispatchEvent(new Event('controllerchange'));
        expect(reload).not.toHaveBeenCalled();
    });

    it('reloads a tab whose worker another tab already switched', async () => {
        await registered();
        registration.deploy();
        clickReload();
        expect(reload).toHaveBeenCalledOnce();
    });

    it('is never made in the packaged app', async () => {
        vi.spyOn(Capacitor, 'isNativePlatform').mockReturnValue(true);
        const { checkForUpdate } = await registered();
        await checkForUpdate();
        expect(container.register).not.toHaveBeenCalled();
        expect(registration.update).not.toHaveBeenCalled();
    });
});

describe('registerServiceWorker', () => {
    it('does nothing in a browser without service workers', async () => {
        vi.stubGlobal('navigator', {});
        await registered();
        expect(container.register).not.toHaveBeenCalled();
    });

    it('registers once, however often the layout mounts', async () => {
        const { registerServiceWorker } = await registered();
        registerServiceWorker();
        await settled();
        expect(container.register).toHaveBeenCalledOnce();
    });

    it('does not report a browser that blocks service workers', async () => {
        container.register.mockRejectedValueOnce(
            new DOMException('Blocked', 'SecurityError'),
        );
        await registered();
        expect(Sentry.captureException).not.toHaveBeenCalled();
    });

    it('waits for the page to load', async () => {
        Object.assign(document, { readyState: 'loading' });
        await registered();
        expect(container.register).not.toHaveBeenCalled();
        window.dispatchEvent(new Event('load'));
        expect(container.register).toHaveBeenCalledWith('/service-worker.js');
    });

    it('reports a failed registration, unless offline or in maintenance', async () => {
        const error = new TypeError('Failed to register');
        container.register.mockRejectedValueOnce(error);
        await registered();
        expect(Sentry.captureException).toHaveBeenCalledWith(error, {
            level: 'warning',
        });

        for (const store of [network.offline, network.maintenance]) {
            vi.mocked(Sentry.captureException).mockClear();
            store.set(true);
            container.register.mockRejectedValueOnce(error);
            await registered();
            expect(Sentry.captureException).not.toHaveBeenCalled();
            store.set(false);
        }
    });
});

describe('checkForUpdate', () => {
    it('does nothing before the worker is registered', async () => {
        vi.resetModules();
        const { checkForUpdate } = await import('#lib/service-worker.ts');
        await checkForUpdate();
        expect(registration.update).not.toHaveBeenCalled();
    });

    it('fetches the worker again', async () => {
        const { checkForUpdate } = await registered();
        await checkForUpdate();
        expect(registration.update).toHaveBeenCalledOnce();
    });

    it('asks once for checks that come together', async () => {
        const { checkForUpdate } = await registered();
        await Promise.all([checkForUpdate(), checkForUpdate()]);
        expect(registration.update).toHaveBeenCalledOnce();
    });

    it('stops while a new worker installs or waits', async () => {
        const { checkForUpdate } = await registered();
        registration.installing = newWorker();
        await checkForUpdate();
        registration.installing = null;
        registration.waiting = { postMessage: vi.fn() };
        await checkForUpdate();
        expect(registration.update).not.toHaveBeenCalled();
    });

    it.each([
        ['offline', network.offline],
        ['in maintenance', network.maintenance],
    ])('stays quiet %s', async (_, store) => {
        const { checkForUpdate } = await registered();
        store.set(true);
        registration.update.mockRejectedValueOnce(new TypeError('Failed'));
        await checkForUpdate();
        expect(registration.update).toHaveBeenCalledOnce();
        expect(Sentry.captureException).not.toHaveBeenCalled();
    });

    it('reports a worker that cannot be fetched from a reachable server', async () => {
        const { checkForUpdate } = await registered();
        const error = new TypeError('bad HTTP response code (404)');
        registration.update.mockRejectedValueOnce(error);
        await checkForUpdate();
        expect(Sentry.captureException).toHaveBeenCalledWith(error, {
            level: 'warning',
        });
    });
});

describe('followUpdate', () => {
    it('looks at once, then on each return to the app or of the server', async () => {
        const { followUpdate } = await registered();
        const stop = followUpdate();
        await settled();
        window.dispatchEvent(new Event('focus'));
        await settled();
        document.dispatchEvent(new Event('visibilitychange'));
        await settled();
        network.offline.set(true);
        network.offline.set(false);
        await settled();
        expect(registration.update).toHaveBeenCalledTimes(4);

        stop();
        window.dispatchEvent(new Event('focus'));
        network.offline.set(true);
        network.offline.set(false);
        await settled();
        expect(registration.update).toHaveBeenCalledTimes(4);
    });

    it('waits for the server when it starts offline', async () => {
        const { followUpdate } = await registered();
        network.offline.set(true);
        const stop = followUpdate();
        await settled();
        expect(registration.update).not.toHaveBeenCalled();
        stop();
    });

    it('does not look while the app is hidden', async () => {
        const { followUpdate } = await registered();
        const stop = followUpdate();
        await settled();
        Object.assign(document, { visibilityState: 'hidden' });
        document.dispatchEvent(new Event('visibilitychange'));
        await settled();
        expect(registration.update).toHaveBeenCalledOnce();
        stop();
    });

    it('looks again every few minutes while the tab stays in front', async () => {
        const { followUpdate } = await registered();
        vi.useFakeTimers();
        const stop = followUpdate();
        await vi.advanceTimersByTimeAsync(10 * 60 * 1000);
        expect(registration.update).toHaveBeenCalledTimes(2);
        stop();
        await vi.advanceTimersByTimeAsync(10 * 60 * 1000);
        expect(registration.update).toHaveBeenCalledTimes(2);
    });
});
