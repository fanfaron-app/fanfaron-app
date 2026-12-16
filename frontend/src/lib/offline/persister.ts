import {
    type AsyncStorage,
    experimental_createQueryPersister,
    type PersistedQuery,
} from '@tanstack/query-persist-client-core';
import type { Query, QueryCache, QueryState } from '@tanstack/svelte-query';
import { getDb } from './db';
import { getCacheIdentity, isCurrentOwner, requestOwner } from './identity';

/** Raise it when a query function changes the shape of what it returns: the
 *  copies saved before are then dropped. */
const QUERY_SHAPES = '1';

/** The copies saved with another value are dropped: they come from a build
 *  whose query functions or API answered in another shape. */
export const PERSIST_BUSTER = `${QUERY_SHAPES}:${__API_SCHEMA__}`;

/** The prefix of the persister's storage keys, its default. */
const PREFIX = 'tanstack-query';

/** What the store holds under a key. Null is a save that was given up. */
type Stored = PersistedQuery | null;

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
        if (!value || !available()) return;
        // The user is taken now: a sign-out while the database opens drops
        // the save.
        const owner = requestOwner();
        const begun = deletions;
        try {
            const sender = await owner;
            if (!sender) return;
            const db = await getDb();
            if (!isCurrentOwner(sender)) return;
            if ((deletedAt.get(key) ?? 0) > begun) return;
            await db.put('queries', value, `${sender.id}:${key}`);
        } catch {
            // Quota or clone failures must never break a live query.
        }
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

/** The queries about to take a copy restored from the device. */
const restoring = new Set<string>();

/** The query caches whose queries are followed. */
const followed = new WeakSet<QueryCache>();

/** Follow the queries of a cache: a query whose data comes from the device
 *  is marked until other data replaces it, from the server or not, or until
 *  the query goes. */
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
            if (restoring.delete(hash)) restored.add(hash);
            else restored.delete(hash);
        }
    });
}

/** Whether the data of a query is a copy restored from the device, which the
 *  server has not confirmed yet. */
export function restoredFromDevice(queryHash: string): boolean {
    return restored.has(queryHash);
}

/** The first page of a list loaded page by page, or the data unchanged.
 *  Restored, a list then refreshes one page, as on a first visit, rather
 *  than every page it held. */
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
        serialize(persisted) {
            const live = queryCache().get(persisted.queryHash);
            if (live?.state !== persisted.state) return null;
            const { data, dataUpdatedAt, errorUpdatedAt } = persisted.state;
            return {
                buster: persisted.buster,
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
        deserialize: (stored) => stored as PersistedQuery,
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
            restoring.add(query.queryHash);
            // After the persister has set the copy's age, in its own macrotask.
            setTimeout(() => {
                query.fetch().catch(() => {});
            }, 0);
        }
        return data;
    };
    return { ...persister, persisterFn };
}
