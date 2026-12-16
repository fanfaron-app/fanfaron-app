import type { PersistedQuery } from '@tanstack/query-persist-client-core';
import {
    hashKey,
    InfiniteQueryObserver,
    QueryClient,
    QueryObserver,
} from '@tanstack/svelte-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { setCacheIdentity } from './identity';
import {
    createQueryPersister,
    forgetPersisted,
    PERSIST_BUSTER,
    restoredFromDevice,
} from './persister';

/** The `queries` store of the fake database. */
const saved = new Map<string, PersistedQuery>();
const db = {
    get: async (_store: string, key: string) => saved.get(key),
    put: async (_store: string, value: PersistedQuery, key: string) => {
        saved.set(key, value);
    },
    delete: async (_store: string, key: string) => {
        saved.delete(key);
    },
};
vi.mock('./db', async (importOriginal) => ({
    ...(await importOriginal<typeof import('./db')>()),
    getDb: async () => db,
}));

/** What a save waits for before it knows its user, as the session check. */
let checked: Promise<void> = Promise.resolve();
vi.mock('./identity', async (importOriginal) => {
    const original = await importOriginal<typeof import('./identity')>();
    return {
        ...original,
        requestOwner: async () => {
            await checked;
            return original.requestOwner();
        },
    };
});
vi.stubGlobal('indexedDB', {});

/** A query client that saves its queries, as the app's does. */
function client(): QueryClient {
    const queryClient: QueryClient = new QueryClient({
        defaultOptions: {
            queries: {
                staleTime: 30_000,
                retry: false,
                networkMode: 'always',
                persister: createQueryPersister(() =>
                    queryClient.getQueryCache(),
                ).persisterFn,
            },
        },
    });
    return queryClient;
}

/** The store key of a query of user `user`. */
function storeKey(user: string, queryKey: unknown[]): string {
    return `${user}:tanstack-query-${hashKey(queryKey)}`;
}

/** Save `data` for `queryKey`, as an earlier session would have. */
function save(queryKey: unknown[], data: unknown, age = 3 * 86_400_000) {
    saved.set(storeKey('ann', queryKey), {
        buster: PERSIST_BUSTER,
        queryHash: hashKey(queryKey),
        queryKey,
        state: { data, dataUpdatedAt: Date.now() - age },
    } as unknown as PersistedQuery);
}

/** Wait for the saves and the refreshes the persister schedules. */
function settle(): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, 20));
}

beforeEach(() => {
    saved.clear();
    setCacheIdentity('ann');
});

// The saves a test leaves scheduled must not land in the next one.
afterEach(settle);

it('saves what the server answered, under the user', async () => {
    await client().query({
        queryKey: ['events'],
        queryFn: async () => ['rehearsal'],
    });
    await settle();
    expect(saved.get(storeKey('ann', ['events']))?.state.data).toEqual([
        'rehearsal',
    ]);
});

it('shows the saved copy at once, then the answer of the server', async () => {
    save(['events'], ['old']);
    const queryClient = client();
    const queryFn = vi.fn(async () => ['new']);
    const seen: unknown[] = [];
    const observer = new QueryObserver(queryClient, {
        queryKey: ['events'],
        queryFn,
    });
    const unsubscribe = observer.subscribe((result) => {
        if (result.data !== undefined && result.data !== seen.at(-1)) {
            seen.push(result.data);
        }
    });
    await settle();
    unsubscribe();
    expect(seen).toEqual([['old'], ['new']]);
    expect(queryFn).toHaveBeenCalledOnce();
});

it('restores a copy with its age, then refreshes it', async () => {
    save(['events'], ['old'], 60_000);
    const queryClient = client();
    // The refresh never answers: the age is the copy's meanwhile.
    const queryFn = vi.fn(() => new Promise<string[]>(() => {}));
    await queryClient.query({ queryKey: ['events'], queryFn });
    await settle();
    const state = queryClient.getQueryState(['events']);
    expect(Date.now() - (state?.dataUpdatedAt ?? 0)).toBeGreaterThanOrEqual(
        60_000,
    );
    // Even with no screen watching it (TanStack/query#9233).
    expect(queryFn).toHaveBeenCalledOnce();
    await queryClient.cancelQueries();
});

it('drops a copy saved with another schema', async () => {
    save(['events'], ['old']);
    const entry = saved.get(storeKey('ann', ['events']));
    if (entry) entry.buster = 'other';
    const data = await client().query({
        queryKey: ['events'],
        queryFn: async () => ['new'],
    });
    expect(data).toEqual(['new']);
});

it('never shows the copy of another user', async () => {
    save(['events'], ['ann']);
    setCacheIdentity('bob');
    const data = await client().query({
        queryKey: ['events'],
        queryFn: async () => ['bob'],
    });
    expect(data).toEqual(['bob']);
});

it('drops an answer that arrives after a sign-out', async () => {
    const queryClient = client();
    let answer: (data: string[]) => void = () => {};
    const loading = queryClient.query({
        queryKey: ['events'],
        queryFn: () =>
            new Promise<string[]>((resolve) => {
                answer = resolve;
            }),
    });
    await settle();
    // What auth.clear() does.
    setCacheIdentity(null);
    queryClient.clear();
    answer(['ann']);
    await loading.catch(() => {});
    await settle();
    expect(saved.size).toBe(0);
});

it('does not save a search of the piece list', async () => {
    await client().query({
        queryKey: ['pieces', 'brass', 'march', 'all'],
        queryFn: async () => ['march'],
    });
    await settle();
    expect(saved.size).toBe(0);
});

it('does not save a query that asks not to be', async () => {
    await client().query({
        queryKey: ['cite', 'brass', 'pieces', 'ma'],
        queryFn: async () => ['march'],
        meta: { persist: false },
    });
    await settle();
    expect(saved.size).toBe(0);
});

it('saves only the first page of a list', async () => {
    const queryClient = client();
    const observer = new InfiniteQueryObserver(queryClient, {
        queryKey: ['events', 'brass'],
        queryFn: async ({ pageParam }) => ({ page: pageParam }),
        initialPageParam: 0,
        getNextPageParam: (last: { page: number }) => last.page + 1,
    });
    const unsubscribe = observer.subscribe(() => {});
    await settle();
    await observer.fetchNextPage();
    await settle();
    unsubscribe();
    expect(saved.get(storeKey('ann', ['events', 'brass']))?.state.data).toEqual(
        { pages: [{ page: 0 }], pageParams: [0] },
    );
});

it('forgets a copy before the next load reads it', async () => {
    save(['event', 'brass', '1'], { title: 'before' });
    void forgetPersisted(hashKey(['event', 'brass', '1']));
    const data = await client().query({
        queryKey: ['event', 'brass', '1'],
        queryFn: async () => ({ title: 'after' }),
    });
    expect(data).toEqual({ title: 'after' });
});

it('tells a copy restored from the device from an answer', async () => {
    save(['events'], ['old']);
    const queryClient = client();
    let answer: (data: string[]) => void = () => {};
    const queryFn = vi.fn(
        () => new Promise<string[]>((resolve) => (answer = resolve)),
    );
    await queryClient.query({ queryKey: ['events'], queryFn });
    expect(restoredFromDevice(hashKey(['events']))).toBe(true);
    await vi.waitFor(() => expect(queryFn).toHaveBeenCalledOnce());
    answer(['new']);
    await vi.waitFor(() =>
        expect(queryClient.getQueryData(['events'])).toEqual(['new']),
    );
    expect(restoredFromDevice(hashKey(['events']))).toBe(false);
});

it("never saves a band's billing", async () => {
    await client().query({
        queryKey: ['billing', 'brass'],
        queryFn: async () => ({ subscription: null }),
    });
    await settle();
    expect(saved.size).toBe(0);
});

it('lets a failed refresh of a restored copy go unreported', async () => {
    save(['events'], ['old']);
    const queryClient = client();
    const queryFn = vi.fn(async () => {
        throw new Error('offline');
    });
    // Vitest fails the run on an unhandled rejection.
    await queryClient.query({ queryKey: ['events'], queryFn });
    await vi.waitFor(() => expect(queryFn).toHaveBeenCalledOnce());
    await settle();
    expect(queryClient.getQueryData(['events'])).toEqual(['old']);
    expect(restoredFromDevice(hashKey(['events']))).toBe(true);
});

it('drops the mark of a restored copy once other data replaces it', async () => {
    save(['events'], ['old']);
    const queryClient = client();
    const queryFn = vi.fn(() => new Promise<string[]>(() => {}));
    await queryClient.query({ queryKey: ['events'], queryFn });
    queryClient.setQueryData(['events'], ['written']);
    expect(restoredFromDevice(hashKey(['events']))).toBe(false);
    await queryClient.cancelQueries();
});

it('drops the mark of a restored copy with its query', async () => {
    save(['events'], ['old']);
    const queryClient = client();
    const queryFn = vi.fn(() => new Promise<string[]>(() => {}));
    await queryClient.query({ queryKey: ['events'], queryFn });
    await queryClient.cancelQueries();
    queryClient.removeQueries({ queryKey: ['events'] });
    expect(restoredFromDevice(hashKey(['events']))).toBe(false);
});

it('never writes back a copy forgotten while it was being saved', async () => {
    const queryClient = client();
    await queryClient.query({
        queryKey: ['events'],
        queryFn: async () => ['before the write'],
    });
    // The save waits for the session check: the write forgets the copy
    // meanwhile.
    let check: () => void = () => {};
    checked = new Promise((resolve) => (check = resolve));
    await settle();
    await forgetPersisted(hashKey(['events']));
    check();
    checked = Promise.resolve();
    await settle();
    expect(saved.has(storeKey('ann', ['events']))).toBe(false);
});
