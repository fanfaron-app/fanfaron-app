import type { PersistedQuery } from '@tanstack/query-persist-client-core';
import { type DBSchema, type IDBPDatabase, openDB } from 'idb';
import { cacheIdentityKnown } from './identity';

export interface CachedResponse {
    body: string;
    contentType: string;
    cachedAt: number;
}

export interface BlobMeta {
    size: number;
    mime: string;
    lastAccess: number;
}

export interface OfflineSet {
    /** Storage keys, not URLs. A signed URL carries an expiry that rotates, so
     *  the same file recorded twice would compare unequal to itself — and the
     *  sync reads this to decide what to drop. */
    keys: string[];
    savedAt: number;
}

interface FanfareDB extends DBSchema {
    /** JSON GET responses, keyed by `<userId>:<path>`. The index by write
     *  time finds the oldest ones to evict. */
    responses: {
        key: string;
        value: CachedResponse;
        indexes: { cachedAt: number };
    };
    /** Binary files (avatars/logos/receipts, and web-side sheet music), keyed by immutable filename. */
    blobs: { key: string; value: Blob };
    /** Per-blob bookkeeping for LRU eviction of the web-side blob store. */
    blobMeta: { key: string; value: BlobMeta };
    /** The libraries kept offline, keyed by `keepAllSetKey`. */
    offlineSets: { key: string; value: OfflineSet };
    /** The queries TanStack Query saved, keyed by `<userId>:<persister key>`.
     *  Indexed by the time of their data, for the eviction of the oldest, and
     *  by their buster, to tell the copies a restore still accepts. `kept`
     *  marks every page of a list kept offline. */
    queries: {
        key: string;
        value: PersistedQuery & { kept?: true };
        indexes: { dataUpdatedAt: number; buster: string };
    };
}

/** The key of the offline set that keeps a band's whole library. */
export function keepAllSetKey(user: string, slug: string): string {
    return `${user}:${slug}:__all__`;
}

/** The user and the band of a keepAllSetKey, or null for another key. */
export function parseKeepAllSetKey(
    key: string,
): { user: string; slug: string } | null {
    const match = /^([^:]+):([^:]+):__all__$/.exec(key);
    return match ? { user: match[1], slug: match[2] } : null;
}

const DB_NAME = 'fanfaron-offline';
const DB_VERSION = 5;

let dbPromise: Promise<IDBPDatabase<FanfareDB>> | null = null;

/** The offline database, open once the user is known. While a tab on an
 *  older version of the app blocks its upgrade, it fails at once. */
export function getDb(): Promise<IDBPDatabase<FanfareDB>> {
    // The identity gate belongs here rather than at each call site: two of these
    // four stores carry the user id in their keys, every namespaced read and
    // write in the app goes through this function, and a page that forgot to
    // wait would fail silently — a cache read under the wrong name is a miss,
    // and a miss offline reads as "not on this device". Which is what it did:
    // on a cold start the leaf page's load reached the cache before the session
    // was restored, every time. Awaited once, since the promise is memoised.
    dbPromise ??= open();
    // While another tab blocks the upgrade, the open request waits. Every use
    // fails at once instead of waiting with it.
    return refusal ? Promise.race([dbPromise, refusal]) : dbPromise;
}

/** Fails once another tab blocks the upgrade, until the database opens. */
let refusal: Promise<never> | null = null;

/** Open the database, upgraded to this version of the app. There is one
 *  request at a time: a second one would wait behind the first. */
function open(): Promise<IDBPDatabase<FanfareDB>> {
    let refuse: (reason: Error) => void = () => {};
    const refused = new Promise<never>((_, reject) => {
        refuse = reject;
    });
    // Avoid an unhandled rejection when no caller is waiting.
    refused.catch(() => {});
    refusal = refused;
    const opening = (async () => {
        await cacheIdentityKnown();
        return openDB<FanfareDB>(DB_NAME, DB_VERSION, {
            upgrade(db, oldVersion, _newVersion, transaction) {
                if (oldVersion < 1) {
                    db.createObjectStore('responses');
                    db.createObjectStore('blobs');
                    db.createObjectStore('blobMeta');
                }
                if (oldVersion < 2) {
                    db.createObjectStore('offlineSets');
                }
                if (oldVersion < 3) {
                    transaction
                        .objectStore('responses')
                        .createIndex('cachedAt', 'cachedAt');
                }
                if (oldVersion < 4) {
                    db.createObjectStore('queries').createIndex(
                        'dataUpdatedAt',
                        'state.dataUpdatedAt',
                    );
                }
                if (oldVersion < 5) {
                    transaction
                        .objectStore('queries')
                        .createIndex('buster', 'buster');
                }
            },
            // Another tab, still on an older version of the app, keeps the
            // database open, so it cannot upgrade. Waiting would hang every
            // offline read. The callers take the failure as an empty cache.
            blocked() {
                refuse(
                    new Error('The offline database is open in another tab'),
                );
            },
        });
    })();
    opening.then(
        () => {
            if (refusal === refused) refusal = null;
        },
        () => {
            // A failed open is tried again on the next use.
            if (dbPromise === opening) dbPromise = null;
            if (refusal === refused) refusal = null;
        },
    );
    return opening;
}
