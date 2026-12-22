import {
    type AsyncStorage,
    experimental_createQueryPersister,
    type PersistedQuery,
} from '@tanstack/query-persist-client-core';
import {
    hashKey,
    type Query,
    type QueryCache,
    type QueryClient,
    type QueryKey,
    type QueryState,
    replaceEqualDeep,
} from '@tanstack/svelte-query';
import type { QueryFamily } from '#lib/query.ts';
import { getDb, parseKeepAllSetKey } from './db';
import { getCacheIdentity, isCurrentOwner, requestOwner } from './identity';
import { getKeepAll } from './keep-all';

/** Raise it when a query function changes the shape of what it returns: the
 *  copies saved before are then dropped. */
const QUERY_SHAPES = '1';

/** The copies saved with another value are dropped: they come from a build
 *  whose query functions or API answered in another shape. */
export const PERSIST_BUSTER = `${QUERY_SHAPES}:${__API_SCHEMA__}`;

/** The same for the queries a library kept offline needs, from the shape of
 *  their answers only: a change elsewhere in the API keeps the library. */
export const KEPT_BUSTER = `${QUERY_SHAPES}:${__KEPT_API_SCHEMA__}`;

/** The families of queries a library kept offline needs: the band, the
 *  lists of its pieces and each piece. */
const KEPT_FAMILIES = new Set<string>([
    'fanfare',
    'pieces',
    'piece',
] satisfies QueryFamily[]);

/** The buster a copy of a query is saved with. */
function busterFor(queryKey: readonly unknown[]): string {
    return KEPT_FAMILIES.has(String(queryKey[0]))
        ? KEPT_BUSTER
        : PERSIST_BUSTER;
}

/** The prefix of the persister's storage keys, its default. */
const PREFIX = 'tanstack-query';

/** What the store holds under a key. `kept` marks every page of a list kept
 *  offline (saveList). `yieldsToKept` asks not to replace such a copy: it is
 *  never stored. Null is a save that was given up. */
type Stored = (PersistedQuery & { kept?: true; yieldsToKept?: true }) | null;

/** IndexedDB is absent during build/prerender; persisting is a no-op there. */
function available(): boolean {
    return typeof indexedDB !== 'undefined';
}

/** The deletions in progress. A read waits for them, so that a copy being
 *  forgotten is never restored. */
let forgetting: Promise<void> = Promise.resolve();

/** A counter of the deletions, and the last one of each key. A save begun
 *  before a deletion of its key is dropped: it holds the copy forgotten. */
let deletions = 0;
const deletedAt = new Map<string, number>();

/** Save a copy under the current user. It is dropped when its key was
 *  forgotten after `begun`, a count of the deletions: it predates them.
 *  Resolves to whether the copy was written. */
async function put(
    key: string,
    value: Stored,
    begun: number,
): Promise<boolean> {
    if (!value || !available()) return false;
    // The user is taken now: a sign-out while the database opens drops the
    // save.
    const owner = requestOwner();
    let written = false;
    try {
        const sender = await owner;
        if (!sender) return false;
        const db = await getDb();
        if (!isCurrentOwner(sender)) return false;
        if ((deletedAt.get(key) ?? 0) > begun) return false;
        const { yieldsToKept, ...stored } = value;
        const tx = db.transaction('queries', 'readwrite');
        // Read and written in one transaction: a copy of every page saved
        // meanwhile is never replaced.
        const current = yieldsToKept
            ? await tx.store.get(`${sender.id}:${key}`)
            : undefined;
        if (!current?.kept || current.buster !== stored.buster) {
            await tx.store.put(stored, `${sender.id}:${key}`);
            written = true;
        }
        await tx.done;
    } catch {
        // Quota or clone failures must never break a live query.
        return false;
    }
    void trimQueries();
    return written;
}

/** The storage of the persister: the `queries` store, under the user. */
const storage: AsyncStorage<Stored> = {
    async getItem(key) {
        if (!available()) return null;
        try {
            await forgetting;
            const db = await getDb();
            return (
                (await db.get('queries', `${getCacheIdentity()}:${key}`)) ??
                null
            );
        } catch {
            return null;
        }
    },
    async setItem(key, value) {
        await put(key, value, deletions);
    },
    async removeItem(key) {
        if (!available()) return;
        try {
            const db = await getDb();
            await db.delete('queries', `${getCacheIdentity()}:${key}`);
        } catch {
            // Best-effort.
        }
    },
};

/** Forget the saved copy of a query, so that the next load waits for the
 *  server. */
export function forgetPersisted(queryHash: string): Promise<void> {
    const key = `${PREFIX}-${queryHash}`;
    deletions += 1;
    deletedAt.set(key, deletions);
    const done = forgetting.then(() => storage.removeItem(key));
    forgetting = done;
    return done;
}

/** The store keys of the current user's copies start with this. */
function userPrefix(): string {
    return `${getCacheIdentity()}:${PREFIX}-`;
}

/** The query key a query hash was made from, or null. */
function keyOf(queryHash: string): unknown[] | null {
    try {
        const key: unknown = JSON.parse(queryHash);
        return Array.isArray(key) ? key : null;
    } catch {
        return null;
    }
}

/** The hashes of the queries saved for the current user, that a restore
 *  would show: not those saved for another API schema. One read per buster
 *  for them all: the library sync checks hundreds of pieces at once. */
export async function persistedHashes(): Promise<Set<string>> {
    if (!available()) return new Set();
    try {
        await forgetting;
        const db = await getDb();
        const prefix = userPrefix();
        const hashes = new Set<string>();
        for (const buster of new Set([PERSIST_BUSTER, KEPT_BUSTER])) {
            const keys = await db.getAllKeysFromIndex(
                'queries',
                'buster',
                buster,
            );
            for (const key of keys) {
                if (!key.startsWith(prefix)) continue;
                const hash = key.slice(prefix.length);
                const queryKey = keyOf(hash);
                if (queryKey && busterFor(queryKey) === buster)
                    hashes.add(hash);
            }
        }
        return hashes;
    } catch {
        return new Set();
    }
}

/** Whether a query is saved for the current user, in a copy that a restore
 *  would show. */
export async function hasPersisted(queryHash: string): Promise<boolean> {
    if (!available()) return false;
    try {
        await forgetting;
        const db = await getDb();
        const stored = await db.get('queries', `${userPrefix()}${queryHash}`);
        return !!stored && stored.buster === busterFor(stored.queryKey);
    } catch {
        return false;
    }
}

/** The mark to pass to saveList, taken before its pages are fetched. */
export function persistMark(): number {
    return deletions;
}

/** Save every page of a list kept offline. The persister does not replace
 *  this copy: the screen holds only the pages scrolled to. `since` is a
 *  persistMark taken before the fetch: a copy forgotten since is not saved.
 *  Resolves to whether it was saved. */
export function saveList(
    queryKey: QueryKey,
    data: { pages: unknown[]; pageParams: unknown[] },
    since: number,
): Promise<boolean> {
    const queryHash = hashKey(queryKey);
    return put(
        `${PREFIX}-${queryHash}`,
        {
            buster: busterFor(queryKey),
            queryHash,
            queryKey,
            state: {
                data,
                dataUpdatedAt: Date.now(),
                errorUpdatedAt: 0,
            } as QueryState,
            kept: true,
        },
        since,
    );
}

/** The stored copy of every page of a list kept offline, if a restore would
 *  show it. */
async function keptCopy(queryKey: QueryKey): Promise<Stored | undefined> {
    await forgetting;
    const db = await getDb();
    const stored = await db.get(
        'queries',
        `${userPrefix()}${hashKey(queryKey)}`,
    );
    if (!stored?.kept || stored.buster !== busterFor(stored.queryKey)) {
        return undefined;
    }
    return stored;
}

/** Whether every page of a list kept offline is saved. */
export async function hasKeptList(queryKey: QueryKey): Promise<boolean> {
    if (!available()) return false;
    try {
        return (await keptCopy(queryKey)) !== undefined;
    } catch {
        return false;
    }
}

/** The page of a saved list that `pageParam` loads, if the copy holds it. */
export async function savedPage(
    queryKey: QueryKey,
    pageParam: unknown,
): Promise<unknown> {
    if (!available()) return undefined;
    try {
        const stored = await keptCopy(queryKey);
        const { pages, pageParams } = (stored?.state.data ?? {}) as {
            pages?: unknown[];
            pageParams?: unknown[];
        };
        const index = pageParams?.indexOf(pageParam) ?? -1;
        return index < 0 ? undefined : pages?.[index];
    } catch {
        return undefined;
    }
}

/** Past this many saved queries, the oldest go, down to the target. The
 *  queries a library kept offline needs do not count, and never go. */
export const QUERY_CACHE_CAP = 1500;
export const QUERY_CACHE_TARGET = 1200;

/** The number of saved queries after the last trim. Above the cap, the kept
 *  queries can hold the number up for good. So the next trim waits for
 *  TRIM_STEP more saves: reading every key on each save would cost too much. */
let lastTotal = 0;
export const TRIM_STEP = 50;

let trimming: Promise<void> | null = null;

/** Whether a store key is a query a library kept offline needs. `kept`
 *  holds `<user>:<slug>` for each library kept. */
function isKept(storeKey: string, kept: Set<string>): boolean {
    const user = storeKey.slice(0, storeKey.indexOf(':'));
    const hash = storeKey.slice(user.length + 1 + PREFIX.length + 1);
    try {
        const [family, slug] = JSON.parse(hash) as unknown[];
        return (
            typeof family === 'string' &&
            KEPT_FAMILIES.has(family) &&
            kept.has(`${user}:${String(slug)}`)
        );
    } catch {
        return false;
    }
}

/**
 * Delete the oldest saved queries once there are more than the cap. A query
 * is saved again each time the server answers it, so the oldest are those
 * not loaded for the longest time.
 */
export function trimQueries(): Promise<void> {
    trimming ??= trim().finally(() => {
        trimming = null;
    });
    return trimming;
}

/** The work of trimQueries, one at a time. */
async function trim(): Promise<void> {
    try {
        const db = await getDb();
        // A cheap check first: under the cap, the keys need not be read.
        const total = await db.count('queries');
        // Fewer than last time: the store was cleared, or copies forgotten.
        if (total < lastTotal) lastTotal = 0;
        if (total <= QUERY_CACHE_CAP || total < lastTotal + TRIM_STEP) return;
        const tx = db.transaction(['queries', 'offlineSets'], 'readwrite');
        const sets = await tx.objectStore('offlineSets').getAllKeys();
        const kept = new Set(
            sets
                .map(parseKeepAllSetKey)
                .filter((set) => set !== null)
                .map((set) => `${set.user}:${set.slug}`),
        );
        const queries = tx.objectStore('queries');
        const keys = await queries.getAllKeys();
        let count = keys.filter((key) => !isKept(key, kept)).length;
        let left = keys.length;
        if (count > QUERY_CACHE_CAP) {
            let cursor = await queries.index('dataUpdatedAt').openKeyCursor();
            while (cursor && count > QUERY_CACHE_TARGET) {
                const key = cursor.primaryKey;
                if (!isKept(key, kept)) {
                    await queries.delete(key);
                    count--;
                    left--;
                }
                cursor = await cursor.continue();
            }
        }
        await tx.done;
        lastTotal = left;
    } catch {
        // Best-effort: eviction must never break a live query.
    }
}

/** Whether a query is a search of the piece list. There would be one copy
 *  per search typed, and the same search is rarely typed again. */
function isPieceSearch(query: Query): boolean {
    const [family, , search] = query.queryKey;
    return family === 'pieces' && typeof search === 'string' && search !== '';
}

/** Whether a query is saved on the device. Never a band's billing: an old
 *  copy could show the payment forms of a band that has paid since. */
function persistable(query: Query): boolean {
    return (
        query.meta?.persist !== false &&
        query.queryKey[0] !== 'billing' &&
        !isPieceSearch(query)
    );
}

/** The queries whose data is a copy restored from the device, not yet
 *  replaced by an answer of the server. */
const restored = new Set<string>();

/** The queries about to take a copy restored from the device, with that
 *  copy. */
const restoring = new Map<string, unknown>();

/** The query caches whose queries are followed. */
const followed = new WeakSet<QueryCache>();

/** Follow the queries of a cache: a query whose data comes from the device
 *  is marked until a request brings other data, or until the query goes. A
 *  copy patched by hand (setQueryData after a write) is still that copy. A
 *  restore that never lands, cancelled meanwhile, marks nothing. */
function follow(cache: QueryCache): void {
    if (followed.has(cache)) return;
    followed.add(cache);
    cache.subscribe((event) => {
        const hash = event.query.queryHash;
        if (event.type === 'removed') {
            restoring.delete(hash);
            restored.delete(hash);
        } else if (
            event.type === 'updated' &&
            event.action.type === 'success'
        ) {
            const copy = restoring.get(hash);
            restoring.delete(hash);
            // By content: TanStack keeps the object already in the cache when
            // the copy equals it (another restore of the same copy).
            const data = event.query.state.data;
            if (copy !== undefined && replaceEqualDeep(data, copy) === data) {
                restored.add(hash);
            } else if (!event.action.manual) {
                restored.delete(hash);
            }
        }
    });
}

/** Whether the data of a query is a copy restored from the device, which the
 *  server has not confirmed yet. */
export function restoredFromDevice(queryHash: string): boolean {
    return restored.has(queryHash);
}

/** Whether a query is a list of pieces kept offline: those of a band whose
 *  library is kept, without a search. saveList saves every page of them. */
async function isKeptList(queryKey: QueryKey): Promise<boolean> {
    const [family, slug, search] = queryKey;
    if (family !== 'pieces' || search !== '' || typeof slug !== 'string') {
        return false;
    }
    try {
        return await getKeepAll(slug);
    } catch {
        return false;
    }
}

/** The first page of a list loaded page by page, or the data unchanged.
 *  Restored, a list then refreshes one page, as on a first visit, rather
 *  than every page it held. Its next pages load as usual. */
function firstPage(data: unknown): unknown {
    const pages = (data as { pages?: unknown })?.pages;
    const pageParams = (data as { pageParams?: unknown })?.pageParams;
    if (!Array.isArray(pages) || !Array.isArray(pageParams)) return data;
    return { pages: pages.slice(0, 1), pageParams: pageParams.slice(0, 1) };
}

/**
 * The persister of the app's queries.
 *
 * A query with no data in memory shows its saved copy at once, and refreshes
 * it from the server (TanStack's experimental_createQueryPersister).
 * `queryCache` gives the live queries: a copy is saved only while it is still
 * the data of a query in the cache, not after a sign-out cleared it.
 */
export function createQueryPersister(queryCache: () => QueryCache) {
    const persister = experimental_createQueryPersister<Stored>({
        storage,
        prefix: PREFIX,
        buster: PERSIST_BUSTER,
        // No age limit: a library kept offline is read for weeks.
        maxAge: Number.POSITIVE_INFINITY,
        // persisterFn below refreshes every restored copy itself.
        refetchOnRestore: false,
        filters: { predicate: persistable },
        async serialize(persisted) {
            const key = `${PREFIX}-${persisted.queryHash}`;
            const begun = deletions;
            const current = () =>
                queryCache().get(persisted.queryHash)?.state ===
                    persisted.state && (deletedAt.get(key) ?? 0) <= begun;
            if (!current()) return null;
            // Its copy of every page stays. Before the first, the page on
            // screen is saved: the list is not left out until then.
            const kept = await isKeptList(persisted.queryKey);
            // A newer answer, or a deletion, came meanwhile.
            if (!current()) return null;
            const { data, dataUpdatedAt, errorUpdatedAt } = persisted.state;
            return {
                ...(kept && { yieldsToKept: true as const }),
                buster: busterFor(persisted.queryKey),
                queryHash: persisted.queryHash,
                queryKey: persisted.queryKey,
                // Only what a restore reads.
                state: {
                    data: firstPage(data),
                    dataUpdatedAt,
                    errorUpdatedAt,
                } as QueryState,
            };
        },
        // A list kept offline restores its first page too. Offline, its
        // next pages come from the copy (savedPage).
        deserialize: (stored) => {
            const query = stored as PersistedQuery;
            return {
                ...query,
                // TanStack compares the copy to one buster, PERSIST_BUSTER.
                buster:
                    query.buster === busterFor(query.queryKey)
                        ? PERSIST_BUSTER
                        : 'busted',
                state: { ...query.state, data: firstPage(query.state.data) },
            };
        },
    });
    /**
     * The persister's own, which also refreshes every restored copy and marks
     * it until then (restoredFromDevice). The mark is taken before the query
     * takes the data, so a screen never sees the data without it.
     *
     * Every copy is refreshed, even one saved a moment ago: it may predate a
     * write, whose invalidation was not saved. Even one no screen watches,
     * which TanStack's refresh leaves as it is (TanStack/query#9233). And a
     * failed refresh is caught, where TanStack's is not (TanStack/query#12756).
     */
    const persisterFn: typeof persister.persisterFn = async (
        queryFn,
        context,
        query,
    ) => {
        follow(queryCache());
        let answered = false;
        const data = await persister.persisterFn(
            async (ctx) => {
                const answer = await queryFn(ctx);
                answered = true;
                return answer;
            },
            context,
            query,
        );
        if (!answered) {
            restoring.set(query.queryHash, data);
            // After the persister has set the copy's age, in its own macrotask.
            setTimeout(() => {
                query.fetch().catch(() => {});
            }, 0);
        }
        return data;
    };
    /** Put a copy read from the device into a query by hand, marked as such
     *  (restoredFromDevice) until other data replaces it. */
    function putRestored<T>(
        client: QueryClient,
        queryKey: QueryKey,
        data: T,
        updatedAt: number,
    ): T | undefined {
        follow(queryCache());
        restoring.set(hashKey(queryKey), data);
        return client.setQueryData<T>(queryKey, data, { updatedAt });
    }
    return { ...persister, persisterFn, putRestored };
}
