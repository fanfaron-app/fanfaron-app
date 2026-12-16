import { type CachedResponse, getDb, parseKeepAllSetKey } from './db';
import { getCacheIdentity, isCurrentOwner, type Owner } from './identity';

/** IndexedDB is absent during build/prerender; caching is a no-op there. */
function available(): boolean {
    return typeof indexedDB !== 'undefined';
}

function nsKey(path: string): string {
    return `${getCacheIdentity()}:${path}`;
}

/** Store a successful JSON GET response body for offline use, under the
 *  user who sent the request. Best-effort. */
export async function writeResponse(
    path: string,
    body: string,
    contentType: string,
    owner: Promise<Owner | null>,
): Promise<void> {
    if (!available()) return;
    try {
        const sender = await owner;
        if (!sender) return;
        const db = await getDb();
        // The user may have signed out while the database opened.
        if (!isCurrentOwner(sender)) return;
        await db.put(
            'responses',
            { body, contentType, cachedAt: Date.now() },
            `${sender.id}:${path}`,
        );
    } catch {
        // Quota/transaction failures must never break a live request.
        return;
    }
    void trimResponses();
}

/** Past this many responses, the oldest ones go, down to the target. Each
 *  page of each list is one response. The responses a library kept offline
 *  needs do not count, and never go. */
export const RESPONSE_CACHE_CAP = 1500;
export const RESPONSE_CACHE_TARGET = 1200;

/** What a band's library kept offline needs, for one offline set key: the
 *  band, and its pieces. Without them, the pieces kept offline would not
 *  open. */
interface KeptLibrary {
    band: string;
    pieces: string;
}

/** Whether a request is a search. The offline cache keeps none: there would
 *  be one response per search typed, and offline the same search is rarely
 *  typed again. */
export function isSearch(path: string): boolean {
    return /[?&]search=[^&]/.test(path);
}

/** The library an offline set keeps, or null for another kind of set. The
 *  paths are the band context the band pages load, and those library.ts
 *  warms for the pieces. */
function keptLibrary(setKey: string): KeptLibrary | null {
    const set = parseKeepAllSetKey(setKey);
    if (!set) return null;
    const band = `${set.user}:/api/fanfare/${set.slug}`;
    return { band, pieces: `${band}/pieces` };
}

/** Whether a cache key is a response a library kept offline needs. A search
 *  stored before searches were left out is not. */
function isKept(key: string, kept: KeptLibrary[]): boolean {
    if (isSearch(key)) return false;
    return kept.some((k) => key === k.band || key.startsWith(k.pieces));
}

/** The number of responses after the last trim. Above the cap, the kept
 *  responses can hold the number up for good. So the next trim waits for
 *  TRIM_STEP more responses: reading every key on each write would cost too
 *  much. */
let lastTotal = 0;
export const TRIM_STEP = 50;

let trimming: Promise<void> | null = null;

/**
 * Delete the oldest responses once there are more than the cap. A response
 * read again online is written again, so the oldest ones are those not seen
 * for the longest time.
 */
export function trimResponses(): Promise<void> {
    trimming ??= trim().finally(() => {
        trimming = null;
    });
    return trimming;
}

/** The work of trimResponses, one at a time. */
async function trim(): Promise<void> {
    try {
        const db = await getDb();
        // A cheap check first: under the cap, the keys need not be read.
        const total = await db.count('responses');
        if (total <= RESPONSE_CACHE_CAP || total < lastTotal + TRIM_STEP) {
            return;
        }
        const tx = db.transaction(['responses', 'offlineSets'], 'readwrite');
        const sets = (await tx
            .objectStore('offlineSets')
            .getAllKeys()) as string[];
        const kept = sets.map(keptLibrary).filter((k) => k !== null);
        const responses = tx.objectStore('responses');
        const keys = (await responses.getAllKeys()) as string[];
        let count = keys.filter((key) => !isKept(key, kept)).length;
        let left = keys.length;
        if (count > RESPONSE_CACHE_CAP) {
            let cursor = await responses.index('cachedAt').openKeyCursor();
            while (cursor && count > RESPONSE_CACHE_TARGET) {
                const key = cursor.primaryKey;
                if (!isKept(key, kept)) {
                    await responses.delete(key);
                    count--;
                    left--;
                }
                cursor = await cursor.continue();
            }
        }
        await tx.done;
        lastTotal = left;
    } catch {
        // Best-effort: eviction must never break a live request.
    }
}

/** Read a cached JSON GET response for the current user, or null. */
export async function readResponse(
    path: string,
): Promise<CachedResponse | null> {
    if (!available()) return null;
    try {
        const db = await getDb();
        return (await db.get('responses', nsKey(path))) ?? null;
    } catch {
        return null;
    }
}

/**
 * Whether this path has a cached copy for the current user.
 *
 * Reads the key rather than the record: the callers only want to know whether
 * opening something would work, and a manifest body is not free to deserialise.
 */
export async function hasCached(path: string): Promise<boolean> {
    if (!available()) return false;
    try {
        const db = await getDb();
        return (await db.getKey('responses', nsKey(path))) !== undefined;
    } catch {
        return false;
    }
}

/**
 * Every path cached for the current user. One read for the whole set: the
 * library sync tests hundreds of pieces at once and a get() apiece would be
 * hundreds of transactions.
 */
export async function cachedPaths(): Promise<Set<string>> {
    if (!available()) return new Set();
    try {
        const db = await getDb();
        const prefix = `${getCacheIdentity()}:`;
        const keys = (await db.getAllKeys('responses')) as string[];
        return new Set(
            keys
                .filter((k) => k.startsWith(prefix))
                .map((k) => k.slice(prefix.length)),
        );
    } catch {
        return new Set();
    }
}

/** Wipe all cached data (on logout / account switch). */
export async function clearCache(): Promise<void> {
    lastTotal = 0;
    if (!available()) return;
    try {
        const db = await getDb();
        await Promise.all([
            db.clear('responses'),
            db.clear('blobs'),
            db.clear('blobMeta'),
            db.clear('offlineSets'),
            db.clear('queries'),
        ]);
    } catch {
        // ignore
    }
}
