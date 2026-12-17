// The responses that versions of the app before the saved queries (database
// versions 1 to 5) kept for offline use. Upgrading the database keeps only
// those of the libraries kept offline (db.ts): a device updated online may
// start the new version offline, at the gig, before anything replaced them.
// They answer a read when the server cannot be reached, until a sync of the
// library has saved its queries. Remove this file, and the store, once the
// devices have synced.
import { getDb, type LegacyResponse } from './db';
import { getCacheIdentity } from './identity';

/** The store, when this database had one before version 6. */
const STORE = 'responses';

/** The paths answered from what an older version kept, since the server last
 *  answered them. */
const served = new Set<string>();

/** Whether the last answer to `path` came from what an older version kept,
 *  not from the server. A form is never filled from it. */
export function servedFromLegacy(path: string): boolean {
    return served.has(path);
}

/** Note that the server answered `path` itself. */
export function answeredByServer(path: string): void {
    served.delete(path);
}

/** The kept response to a GET of `path` for the current user, or null. */
export async function readLegacyResponse(
    path: string,
): Promise<Response | null> {
    if (typeof indexedDB === 'undefined') return null;
    try {
        const db = await getDb();
        if (!db.objectStoreNames.contains(STORE)) return null;
        const kept: LegacyResponse | undefined = await db.get(
            STORE,
            `${getCacheIdentity()}:${path}`,
        );
        if (!kept) return null;
        served.add(path);
        return new Response(kept.body, {
            status: 200,
            headers: { 'content-type': kept.contentType },
        });
    } catch {
        return null;
    }
}

/** Delete the kept responses of a band, for the current user: its library
 *  has its saved queries now, or is no longer kept. */
export async function dropLegacyLibrary(slug: string): Promise<void> {
    if (typeof indexedDB === 'undefined') return;
    try {
        const db = await getDb();
        if (!db.objectStoreNames.contains(STORE)) return;
        const band = `${getCacheIdentity()}:/api/fanfare/${slug}`;
        // The band, and what is under it: not a band whose slug starts the
        // same way.
        await db.delete(STORE, band);
        await db.delete(STORE, IDBKeyRange.bound(`${band}/`, `${band}/\uffff`));
    } catch {
        // Best-effort: the next sync tries again.
    }
}
