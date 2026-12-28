import type { PersistedQuery } from '@tanstack/query-persist-client-core';
import {
    hashKey,
    InfiniteQueryObserver,
    QueryClient,
    QueryObserver,
} from '@tanstack/svelte-query';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { keepAllSetKey } from './db';
import { setCacheIdentity } from './identity';
import {
    createQueryPersister,
    forgetPersisted,
    hasKeptList,
    hasPersisted,
    KEPT_BUSTER,
    PERSIST_BUSTER,
    persistedHashes,
    persistMark,
    QUERY_CACHE_CAP,
    QUERY_CACHE_TARGET,
    restoredFromDevice,
    savedPage,
    saveList,
    TRIM_STEP,
    trimQueries,
} from './persister';

/** The `queries` store of the fake database. */
const saved = new Map<string, PersistedQuery>();
/** The keys of the `offlineSets` store: the libraries kept offline. */
let sets: string[] = [];

/** Holds the reads of saved queries while set. */
let readGate: Promise<void> | undefined;
/** Whether a read of a saved query is waiting at the gate. */
let readWaiting = false;

/** Holds the deletions of saved queries while set. */
let deleteGate: Promise<void> | undefined;

/** Holds the opening of the database while set. */
let dbGate: Promise<void> | undefined;
/** Whether an opening of the database is waiting at the gate. */
let dbWaiting = false;

/** Delete a saved query, once the gate opens. */
async function deleteSaved(key: string): Promise<void> {
    await deleteGate;
    saved.delete(key);
}

/** Read a saved query, once the gate opens. */
async function readSaved(key: string): Promise<PersistedQuery | undefined> {
    if (readGate) {
        readWaiting = true;
        await readGate;
    }
    return saved.get(key);
}

/** The keys of the saved queries. */
function savedKeys(): string[] {
    return [...saved.keys()];
}

/** A key cursor over `keys`, from position `i`, as idb gives one. */
function keyCursor(keys: string[], i: number) {
    if (i >= keys.length) return null;
    return {
        primaryKey: keys[i],
        continue: async () => keyCursor(keys, i + 1),
    };
}

/** The two stores a trim reads, in one transaction. */
const stores = {
    offlineSets: { getAllKeys: async () => sets },
    queries: {
        getAllKeys: async () => savedKeys(),
        index: () => ({
            openKeyCursor: async () =>
                keyCursor(
                    savedKeys().sort(
                        (a, b) =>
                            (saved.get(a)?.state.dataUpdatedAt ?? 0) -
                            (saved.get(b)?.state.dataUpdatedAt ?? 0),
                    ),
                    0,
                ),
        }),
        delete: deleteSaved,
        get: readSaved,
        put: async (value: PersistedQuery, key: string) => {
            saved.set(key, value);
        },
    },
};
const db = {
    get: async (_store: string, key: string) => readSaved(key),
    getKey: async (_store: string, key: string) =>
        saved.has(key) ? key : undefined,
    getAllKeysFromIndex: async (
        _store: string,
        _index: string,
        buster: string,
    ) => savedKeys().filter((key) => saved.get(key)?.buster === buster),
    count: async () => saved.size,
    put: async (_store: string, value: PersistedQuery, key: string) => {
        saved.set(key, value);
    },
    delete: async (_store: string, key: string) => deleteSaved(key),
    transaction: () => ({
        objectStore: (name: keyof typeof stores) => stores[name],
        store: stores.queries,
        done: Promise.resolve(),
    }),
};
vi.mock('./db', async (importOriginal) => ({
    ...(await importOriginal<typeof import('./db')>()),
    getDb: async () => {
        if (dbGate) {
            dbWaiting = true;
            await dbGate;
        }
        return db;
    },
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

/** The bands whose library is kept on this device, and what the check of
 *  the preference waits for. */
const keptBands = new Set<string>();
let keepChecked: Promise<void> = Promise.resolve();
vi.mock('./keep-all', () => ({
    getKeepAll: async (slug: string) => {
        await keepChecked;
        return keptBands.has(slug);
    },
}));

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

/** The buster this build saves a query with. */
function busterOf(queryKey: unknown[]): string {
    return ['fanfare', 'pieces', 'piece'].includes(String(queryKey[0]))
        ? KEPT_BUSTER
        : PERSIST_BUSTER;
}

/** Save `data` for `queryKey`, as an earlier session would have. */
function save(
    queryKey: unknown[],
    data: unknown,
    age = 3 * 86_400_000,
    user = 'ann',
) {
    saved.set(storeKey(user, queryKey), {
        buster: busterOf(queryKey),
        queryHash: hashKey(queryKey),
        queryKey,
        state: { data, dataUpdatedAt: Date.now() - age },
    } as unknown as PersistedQuery);
}

/** Three pages of a list, as the library sync saves them. */
const allPages = {
    pages: [{ page: 0 }, { page: 1 }, { page: 2 }],
    pageParams: [null, 'c1', 'c2'],
};

/** Wait for the saves and the refreshes the persister schedules. */
function settle(): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, 20));
}

beforeEach(async () => {
    saved.clear();
    sets = [];
    keptBands.clear();
    // Open, even when a test that closed one failed before opening it.
    readGate = undefined;
    readWaiting = false;
    deleteGate = undefined;
    dbGate = undefined;
    dbWaiting = false;
    checked = Promise.resolve();
    keepChecked = Promise.resolve();
    // Also forgets the number of queries after the last trim.
    await trimQueries();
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

it('keeps the mark of a restored copy patched by hand', async () => {
    // A write that patches the list keeps the rest of the old copy: a form
    // must not take it for the server's answer.
    save(['events'], ['old', 'gone']);
    const queryClient = client();
    const queryFn = vi.fn(() => new Promise<string[]>(() => {}));
    await queryClient.query({ queryKey: ['events'], queryFn });
    queryClient.setQueryData<string[]>(['events'], (list) =>
        list?.filter((item) => item !== 'gone'),
    );
    expect(restoredFromDevice(hashKey(['events']))).toBe(true);
    await queryClient.cancelQueries();
});

it('marks a restored copy that lands on the same data', async () => {
    // Another restore put the same copy in first: TanStack keeps that object.
    save(['events'], ['old']);
    const queryClient = client();
    const queryFn = vi.fn(() => new Promise<string[]>(() => {}));
    let open: () => void = () => {};
    readGate = new Promise((resolve) => (open = resolve));
    readWaiting = false;
    const restore = queryClient.query({ queryKey: ['events'], queryFn });
    await vi.waitFor(() => expect(readWaiting).toBe(true));
    createQueryPersister(() => queryClient.getQueryCache()).putRestored(
        queryClient,
        ['events'],
        ['old'],
        0,
    );
    readGate = undefined;
    open();
    await restore;
    expect(restoredFromDevice(hashKey(['events']))).toBe(true);
    await queryClient.cancelQueries();
});

it('never marks an answer when the restore was cancelled', async () => {
    save(['events'], ['old']);
    const queryClient = client();
    const queryFn = vi.fn(async () => ['new']);
    let open: () => void = () => {};
    readGate = new Promise((resolve) => (open = resolve));
    readWaiting = false;
    // Cancelled while the copy is read from the device.
    const restore = queryClient.query({ queryKey: ['events'], queryFn });
    await vi.waitFor(() => expect(readWaiting).toBe(true));
    await queryClient.cancelQueries({ queryKey: ['events'] });
    readGate = undefined;
    open();
    await restore.catch(() => {});
    await vi.waitFor(() =>
        expect(queryClient.getQueryData(['events'])).toEqual(['new']),
    );
    expect(restoredFromDevice(hashKey(['events']))).toBe(false);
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

/** Save every page of a list kept offline, as an earlier session would
 *  have. */
function saveKept(queryKey: unknown[]) {
    save(queryKey, allPages);
    const stored = saved.get(storeKey('ann', queryKey));
    if (stored) {
        saved.set(storeKey('ann', queryKey), {
            ...stored,
            kept: true,
        } as PersistedQuery);
    }
}

it.for([
    ['hasPersisted', (key: unknown[]) => hasPersisted(hashKey(key))],
    [
        'persistedHashes',
        async (key: unknown[]) => (await persistedHashes()).has(hashKey(key)),
    ],
    ['hasKeptList', (key: unknown[]) => hasKeptList(key)],
] as const)('%s waits for a forget in progress', async ([, holds]) => {
    // Else a write that forgot the copy would find it again.
    const queryKey = ['pieces', 'drums', '', 'active'];
    saveKept(queryKey);
    expect(await holds(queryKey)).toBe(true);
    let open: () => void = () => {};
    deleteGate = new Promise((resolve) => (open = resolve));
    const forgotten = forgetPersisted(hashKey(queryKey));
    const held = holds(queryKey);
    await settle();
    open();
    await forgotten;
    expect(await held).toBe(false);
});

it.for([
    ['another user signs in', ['bob']],
    ['the same user signs out and in again', [null, 'ann']],
] as const)(
    'never writes a save for a user gone when %s',
    async ([, users]) => {
        // The cache was wiped at the sign-out: the copy must not come back.
        const queryKey = ['pieces', 'drums', '', 'active'];
        let open: () => void = () => {};
        dbGate = new Promise((resolve) => (open = resolve));
        const written = saveList(queryKey, allPages, persistMark());
        await vi.waitFor(() => expect(dbWaiting).toBe(true));
        for (const user of users) setCacheIdentity(user);
        dbGate = undefined;
        open();
        expect(await written).toBe(false);
        expect(saved.has(storeKey('ann', queryKey))).toBe(false);
    },
);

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

/** Load every page of a list of three pages, as the master pane does. */
async function loadPages(queryClient: QueryClient, queryKey: unknown[]) {
    const observer = new InfiniteQueryObserver(queryClient, {
        queryKey,
        queryFn: async ({ pageParam }) => ({ page: pageParam }),
        initialPageParam: 0,
        getNextPageParam: (last: { page: number }) =>
            last.page < 2 ? last.page + 1 : undefined,
    });
    const unsubscribe = observer.subscribe(() => {});
    await settle();
    await observer.fetchNextPage();
    await observer.fetchNextPage();
    await settle();
    unsubscribe();
}

it('saves the first page of a kept list until every page is saved', async () => {
    keptBands.add('brass');
    await loadPages(client(), ['pieces', 'brass', '', 'active']);
    expect(await hasKeptList(['pieces', 'brass', '', 'active'])).toBe(false);
    expect(
        saved.get(storeKey('ann', ['pieces', 'brass', '', 'active']))?.state
            .data,
    ).toEqual({ pages: [{ page: 0 }], pageParams: [0] });
});

it('never replaces the copy of every page with the pages on screen', async () => {
    keptBands.add('brass');
    const queryKey = ['pieces', 'brass', '', 'active'];
    await saveList(queryKey, allPages, persistMark());
    // Restores the first page, then saves the answer of the server.
    await client().infiniteQuery({
        queryKey,
        queryFn: async () => ({ page: 9 }),
        initialPageParam: null as string | null,
        getNextPageParam: () => undefined,
    });
    await settle();
    expect(saved.get(storeKey('ann', queryKey))?.state.data).toEqual(allPages);
});

it('saves the first page of the piece list of another band', async () => {
    keptBands.add('brass');
    await loadPages(client(), ['pieces', 'drums', '', 'active']);
    expect(
        saved.get(storeKey('ann', ['pieces', 'drums', '', 'active']))?.state
            .data,
    ).toEqual({ pages: [{ page: 0 }], pageParams: [0] });
});

it('never saves a list forgotten while its band was checked', async () => {
    const queryKey = ['pieces', 'drums', '', 'active'];
    let check: () => void = () => {};
    keepChecked = new Promise((resolve) => (check = resolve));
    await client().query({ queryKey, queryFn: async () => ['march'] });
    await settle();
    await forgetPersisted(hashKey(queryKey));
    check();
    keepChecked = Promise.resolve();
    await settle();
    expect(saved.has(storeKey('ann', queryKey))).toBe(false);
});

it('saves every page of a list kept offline, and restores the first', async () => {
    const queryKey = ['pieces', 'brass', '', 'active'];
    expect(await saveList(queryKey, allPages, persistMark())).toBe(true);
    expect(saved.get(storeKey('ann', queryKey))?.state.data).toEqual(allPages);
    expect(await hasKeptList(queryKey)).toBe(true);
    const data = await client().infiniteQuery({
        queryKey,
        queryFn: () => new Promise<{ page: number }>(() => {}),
        initialPageParam: null as string | null,
        getNextPageParam: () => undefined,
    });
    expect(data).toEqual({ pages: [{ page: 0 }], pageParams: [null] });
});

it('never saves a list forgotten after its pages were asked for', async () => {
    const queryKey = ['pieces', 'brass', '', 'active'];
    const since = persistMark();
    await forgetPersisted(hashKey(queryKey));
    expect(await saveList(queryKey, allPages, since)).toBe(false);
    expect(saved.has(storeKey('ann', queryKey))).toBe(false);
});

it('finds the page of a saved list that a cursor loads', async () => {
    const queryKey = ['pieces', 'brass', '', 'active'];
    await saveList(queryKey, allPages, persistMark());
    expect(await savedPage(queryKey, 'c2')).toEqual({ page: 2 });
    expect(await savedPage(queryKey, 'c9')).toBe(undefined);
    expect(await savedPage(['pieces', 'drums', '', 'active'], 'c1')).toBe(
        undefined,
    );
    setCacheIdentity('bob');
    expect(await savedPage(queryKey, 'c2')).toBe(undefined);
});

it('finds no page in a list saved for another API schema', async () => {
    const queryKey = ['pieces', 'brass', '', 'active'];
    save(queryKey, allPages);
    const stored = saved.get(storeKey('ann', queryKey));
    if (stored) stored.buster = 'old';
    expect(await savedPage(queryKey, 'c2')).toBe(undefined);
});

it('lists the queries saved for the current user only', async () => {
    save(['piece', 'brass', '1', ''], { title: 'March' });
    save(['piece', 'brass', '2', ''], { title: 'Waltz' }, 0, 'bob');
    expect(await persistedHashes()).toEqual(
        new Set([hashKey(['piece', 'brass', '1', ''])]),
    );
    expect(await hasPersisted(hashKey(['piece', 'brass', '1', '']))).toBe(true);
    expect(await hasPersisted(hashKey(['piece', 'brass', '2', '']))).toBe(
        false,
    );
});

it("keeps a kept library's queries when only the rest of the API changes", async () => {
    // Saved by a build whose API differs elsewhere.
    save(['piece', 'brass', '1', ''], { title: 'March' });
    save(['events', 'brass'], ['old']);
    const events = saved.get(storeKey('ann', ['events', 'brass']));
    if (events) events.buster = 'other';
    expect(await persistedHashes()).toEqual(
        new Set([hashKey(['piece', 'brass', '1', ''])]),
    );
    const queryClient = client();
    expect(
        await queryClient.query({
            queryKey: ['piece', 'brass', '1', ''],
            queryFn: () => new Promise(() => {}),
        }),
    ).toEqual({ title: 'March' });
    expect(
        await queryClient.query({
            queryKey: ['events', 'brass'],
            queryFn: async () => ['new'],
        }),
    ).toEqual(['new']);
});

it("drops a kept library's query saved with the buster of the whole API", async () => {
    save(['piece', 'brass', '1', ''], { title: 'March' });
    const entry = saved.get(storeKey('ann', ['piece', 'brass', '1', '']));
    if (entry) entry.buster = PERSIST_BUSTER;
    expect(await persistedHashes()).toEqual(new Set());
    expect(await hasPersisted(hashKey(['piece', 'brass', '1', '']))).toBe(
        false,
    );
    const data = await client().query({
        queryKey: ['piece', 'brass', '1', ''],
        queryFn: async () => ({ title: 'Waltz' }),
    });
    expect(data).toEqual({ title: 'Waltz' });
});

it('does not list a query saved for another API schema', async () => {
    // A restore drops it: the library must load it again.
    save(['piece', 'brass', '1', ''], { title: 'March' });
    const entry = saved.get(storeKey('ann', ['piece', 'brass', '1', '']));
    if (entry) entry.buster = 'other';
    expect(await persistedHashes()).toEqual(new Set());
    expect(await hasPersisted(hashKey(['piece', 'brass', '1', '']))).toBe(
        false,
    );
});

/** Save `count` events of a band, the first one the oldest. */
function saveEvents(count: number, from = 0) {
    for (let i = from; i < from + count; i++) {
        save(['event', 'brass', String(i)], {}, 1_000_000 - i);
    }
}

it('keeps every query up to the cap', async () => {
    saveEvents(QUERY_CACHE_CAP);
    await trimQueries();
    expect(saved.size).toBe(QUERY_CACHE_CAP);
});

it('drops the oldest queries past the cap, down to the target', async () => {
    saveEvents(QUERY_CACHE_CAP + 1);
    await trimQueries();
    expect(saved.size).toBe(QUERY_CACHE_TARGET);
    expect(saved.has(storeKey('ann', ['event', 'brass', '0']))).toBe(false);
    expect(
        saved.has(storeKey('ann', ['event', 'brass', String(QUERY_CACHE_CAP)])),
    ).toBe(true);
});

it('spares what a library kept offline needs', async () => {
    sets = [keepAllSetKey('ann', 'brass')];
    // The oldest of all.
    save(['fanfare', 'brass'], {}, 2_000_000);
    save(['pieces', 'brass', '', 'active'], {}, 2_000_000);
    save(['piece', 'brass', '1', ''], {}, 2_000_000);
    // The same band, for another user who does not keep it.
    save(['piece', 'brass', '1', ''], {}, 2_000_000, 'bob');
    saveEvents(QUERY_CACHE_CAP);
    await trimQueries();
    expect(saved.has(storeKey('ann', ['fanfare', 'brass']))).toBe(true);
    expect(saved.has(storeKey('ann', ['pieces', 'brass', '', 'active']))).toBe(
        true,
    );
    expect(saved.has(storeKey('ann', ['piece', 'brass', '1', '']))).toBe(true);
    expect(saved.has(storeKey('bob', ['piece', 'brass', '1', '']))).toBe(false);
    expect(saved.size).toBe(QUERY_CACHE_TARGET + 3);
});

it('waits for more saves before trimming again over kept queries', async () => {
    sets = [keepAllSetKey('ann', 'brass')];
    for (let i = 0; i < QUERY_CACHE_CAP + 1; i++) {
        save(['piece', 'brass', String(i), ''], {});
    }
    await trimQueries();
    saveEvents(TRIM_STEP - 1);
    const read = vi.spyOn(stores.queries, 'getAllKeys');
    await trimQueries();
    expect(read).not.toHaveBeenCalled();
    saveEvents(1, TRIM_STEP - 1);
    await trimQueries();
    expect(read).toHaveBeenCalledOnce();
});
