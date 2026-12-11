import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
    clearCache,
    RESPONSE_CACHE_CAP,
    RESPONSE_CACHE_TARGET,
    TRIM_STEP,
    trimResponses,
    writeResponse,
} from './cache';
import { setCacheIdentity } from './identity';

/** A response in the fake database: its key and when it was written. */
interface Entry {
    key: string;
    cachedAt: number;
}

let entries: Entry[] = [];
let sets: string[] = [];

/** A key cursor over `ordered`, from position `i`, as idb gives one. */
function keyCursor(ordered: Entry[], i: number) {
    if (i >= ordered.length) return null;
    return {
        primaryKey: ordered[i].key,
        continue: async () => keyCursor(ordered, i + 1),
    };
}

const put = vi.fn();
/** The two stores trim reads, in one transaction. */
const stores = {
    offlineSets: { getAllKeys: async () => sets },
    responses: {
        getAllKeys: async () => entries.map((e) => e.key),
        index: () => ({
            openKeyCursor: async () =>
                keyCursor(
                    [...entries].sort((a, b) => a.cachedAt - b.cachedAt),
                    0,
                ),
        }),
        delete: async (key: string) => {
            entries = entries.filter((e) => e.key !== key);
        },
    },
};
const db = {
    put,
    clear: async () => {},
    count: async () => entries.length,
    transaction: () => ({
        objectStore: (name: keyof typeof stores) => stores[name],
        done: Promise.resolve(),
    }),
};
vi.mock('./db', async (importOriginal) => ({
    ...(await importOriginal<typeof import('./db')>()),
    getDb: async () => db,
}));
vi.stubGlobal('indexedDB', {});

beforeEach(async () => {
    // Also forgets the number of responses after the last trim.
    await clearCache();
    put.mockClear();
    entries = [];
    sets = [];
    setCacheIdentity('ann');
});

/** `count` responses of a band's events, the first one the oldest. */
function eventPages(count: number, from = 0): Entry[] {
    return Array.from({ length: count }, (_, i) => ({
        key: `ann:/api/fanfare/brass/events?page=${from + i}`,
        cachedAt: from + i,
    }));
}

describe('writeResponse', () => {
    it('stores the response under the user who sent the request', async () => {
        await writeResponse(
            '/api/events',
            '[]',
            'application/json',
            Promise.resolve({ id: 'ann', clears: 0 }),
        );
        expect(put).toHaveBeenCalledWith(
            'responses',
            expect.objectContaining({ body: '[]' }),
            'ann:/api/events',
        );
    });

    it('stores nothing when no user sent the request', async () => {
        await writeResponse(
            '/api/events',
            '[]',
            'application/json',
            Promise.resolve(null),
        );
        expect(put).not.toHaveBeenCalled();
    });

    it('stores nothing once that user has signed out', async () => {
        const owner = Promise.resolve({ id: 'ann', clears: 0 });
        setCacheIdentity(null);
        await writeResponse('/api/events', '[]', 'application/json', owner);
        expect(put).not.toHaveBeenCalled();
    });
});

describe('trimResponses', () => {
    it('keeps every response up to the cap', async () => {
        entries = eventPages(RESPONSE_CACHE_CAP);

        await trimResponses();

        expect(entries).toHaveLength(RESPONSE_CACHE_CAP);
    });

    it('deletes the oldest responses past the cap, down to the target', async () => {
        entries = eventPages(RESPONSE_CACHE_CAP + 1);

        await trimResponses();

        expect(entries).toHaveLength(RESPONSE_CACHE_TARGET);
        // The newest ones stay.
        expect(entries[0].cachedAt).toBe(
            RESPONSE_CACHE_CAP + 1 - RESPONSE_CACHE_TARGET,
        );
    });

    it('keeps the band and the pieces of a library kept offline, however old', async () => {
        const library = [
            { key: 'ann:/api/fanfare/brass', cachedAt: -3 },
            { key: 'ann:/api/fanfare/brass/pieces?limit=20', cachedAt: -2 },
            { key: 'ann:/api/fanfare/brass/pieces/p1', cachedAt: -1 },
        ];
        const gone = [
            // Another band's pieces, not kept offline.
            { key: 'ann:/api/fanfare/jazz/pieces/p2', cachedAt: -5 },
            // A search: the library sync never makes one.
            { key: 'ann:/api/fanfare/brass/pieces?search=march', cachedAt: -4 },
            // The band's events.
            { key: 'ann:/api/fanfare/brass/events', cachedAt: -4 },
        ];
        entries = [...library, ...gone, ...eventPages(RESPONSE_CACHE_CAP)];
        sets = ['ann:brass:__all__'];

        await trimResponses();

        expect(entries).toEqual(expect.arrayContaining(library));
        for (const entry of gone) expect(entries).not.toContainEqual(entry);
        // The kept responses do not count.
        expect(entries).toHaveLength(RESPONSE_CACHE_TARGET + library.length);
    });

    it('leaves the other responses alone when only kept ones go past the cap', async () => {
        sets = ['ann:brass:__all__'];
        entries = [
            ...Array.from({ length: RESPONSE_CACHE_CAP }, (_, i) => ({
                key: `ann:/api/fanfare/brass/pieces/p${i}`,
                cachedAt: i,
            })),
            ...eventPages(10, RESPONSE_CACHE_CAP),
        ];

        await trimResponses();

        expect(entries).toHaveLength(RESPONSE_CACHE_CAP + 10);
    });

    it('trims again once more responses came in', async () => {
        sets = ['ann:brass:__all__'];
        entries = [
            ...Array.from({ length: RESPONSE_CACHE_CAP }, (_, i) => ({
                key: `ann:/api/fanfare/brass/pieces/p${i}`,
                cachedAt: i,
            })),
            ...eventPages(10, RESPONSE_CACHE_CAP),
        ];
        await trimResponses();
        // The library is no longer kept: its pieces may go, but not at once.
        sets = [];

        await trimResponses();
        expect(entries).toHaveLength(RESPONSE_CACHE_CAP + 10);

        entries.push(...eventPages(TRIM_STEP, 2 * RESPONSE_CACHE_CAP));
        await trimResponses();
        expect(entries).toHaveLength(RESPONSE_CACHE_TARGET);
    });

    it('trims once a write goes past the cap', async () => {
        entries = eventPages(RESPONSE_CACHE_CAP + 1);

        await writeResponse(
            '/api/events',
            '[]',
            'application/json',
            Promise.resolve({ id: 'ann', clears: 0 }),
        );
        await trimResponses();

        expect(entries).toHaveLength(RESPONSE_CACHE_TARGET);
    });
});
