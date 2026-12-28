import { expect, test, vi } from 'vitest';
import { clearCache } from './cache';

/** The stores of the fake database, as its upgrade from nothing creates
 *  them in db.ts. */
const stores = new Set<string>();
const clear = vi.fn(async (_store: string) => {});
const index = { createIndex: () => {} };

vi.mock('idb', () => ({
    openDB: async (
        _name: string,
        version: number,
        { upgrade }: { upgrade: (...args: unknown[]) => void },
    ) => {
        const db = {
            createObjectStore: (name: string) => {
                stores.add(name);
                return index;
            },
            objectStoreNames: { contains: (name: string) => stores.has(name) },
            clear,
        };
        upgrade(db, 0, version, { objectStore: () => index });
        return db;
    },
}));
vi.mock('./identity', () => ({ cacheIdentityKnown: async () => {} }));
vi.stubGlobal('indexedDB', {});

/** The stores clearCache wiped. */
function cleared(): string[] {
    return clear.mock.calls.map(([store]) => store).sort();
}

test('clearCache wipes every store of the offline database', async () => {
    await clearCache();
    expect(stores.size).toBeGreaterThan(0);
    expect(cleared()).toEqual([...stores].sort());
});

test('clearCache wipes the responses kept by an older version', async () => {
    // Only a database created before version 6 has this store.
    await clearCache();
    stores.add('responses');
    clear.mockClear();
    await clearCache();
    expect(cleared()).toContain('responses');
});
