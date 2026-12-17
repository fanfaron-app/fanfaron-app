import { getDb } from './db';

/** Wipe all cached data (on logout / account switch). */
export async function clearCache(): Promise<void> {
    // IndexedDB is absent during build/prerender.
    if (typeof indexedDB === 'undefined') return;
    try {
        const db = await getDb();
        await Promise.all([
            // Only in a database created before version 6 (legacy.ts).
            db.objectStoreNames.contains('responses')
                ? db.clear('responses')
                : undefined,
            db.clear('blobs'),
            db.clear('blobMeta'),
            db.clear('offlineSets'),
            db.clear('queries'),
        ]);
    } catch {
        // ignore
    }
}
