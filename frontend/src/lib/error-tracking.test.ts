import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const init = vi.fn();
vi.mock('@sentry/sveltekit', () => ({ init }));
vi.mock('$app/env', () => ({ version: '1795123281441' }));

/** A fresh copy of the module, which starts tracking once per launch. */
async function freshModule() {
    vi.resetModules();
    return import('./error-tracking');
}

/** A localStorage that lives in memory. */
function memoryStorage(): Storage {
    const items = new Map<string, string>();
    return {
        getItem: (key) => items.get(key) ?? null,
        setItem: (key, value) => void items.set(key, value),
        removeItem: (key) => void items.delete(key),
        clear: () => items.clear(),
        key: () => null,
        get length() {
            return items.size;
        },
    };
}

const DSN = 'https://key@bugs.example.org/14';

beforeEach(() => {
    vi.stubGlobal('localStorage', memoryStorage());
    init.mockClear();
});

afterEach(() => {
    vi.unstubAllGlobals();
});

describe('error tracking', () => {
    it('starts on the backend answer and remembers it for the next launch', async () => {
        const first = await freshModule();
        first.followErrorTracking(DSN, 'production');
        first.followErrorTracking(DSN, 'production');

        expect(init).toHaveBeenCalledOnce();
        expect(init.mock.calls[0][0]).toMatchObject({
            dsn: DSN,
            environment: 'production',
            release: '1795123281441',
            // Through the backend, past the content blockers.
            tunnel: '/api/client-errors',
            transportOptions: { fetchOptions: { credentials: 'omit' } },
        });

        const next = await freshModule();
        next.startRememberedErrorTracking();

        expect(init).toHaveBeenCalledTimes(2);
    });

    it('stays off, and forgets, when the backend names no project', async () => {
        localStorage.setItem(
            'fanfaron.errorTracking',
            JSON.stringify({ dsn: DSN, environment: null }),
        );
        const module = await freshModule();
        module.followErrorTracking(null, null);

        expect(init).not.toHaveBeenCalled();
        expect(localStorage.getItem('fanfaron.errorTracking')).toBeNull();
    });

    it.each([
        ['nothing remembered', null],
        ['garbled storage', '{'],
    ])('waits for the backend with %s', async (_case, stored) => {
        if (stored) {
            localStorage.setItem('fanfaron.errorTracking', stored);
        }
        const module = await freshModule();
        module.startRememberedErrorTracking();

        expect(init).not.toHaveBeenCalled();
    });

    it('still reports when storage is blocked', async () => {
        vi.stubGlobal('localStorage', {
            setItem: () => {
                throw new DOMException('denied', 'SecurityError');
            },
        });
        const module = await freshModule();
        module.followErrorTracking(DSN, null);

        expect(init).toHaveBeenCalledOnce();
        expect(init.mock.calls[0][0].environment).toBeUndefined();
    });

    it('scrubs what it sends', async () => {
        const module = await freshModule();
        module.followErrorTracking(DSN, null);
        const options = init.mock.calls[0][0];

        expect(
            options.beforeSend({ message: 'anne@example.org' }).message,
        ).toBe('[Filtered]');
        expect(
            options.beforeBreadcrumb({ message: 'anne@example.org' }).message,
        ).toBe('[Filtered]');
        expect(
            options
                .integrations([{ name: 'BrowserSession' }, { name: 'Dedupe' }])
                .map(({ name }: { name: string }) => name),
        ).toEqual(['Dedupe']);
    });
});
