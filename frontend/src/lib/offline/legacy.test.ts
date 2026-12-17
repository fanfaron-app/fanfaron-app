import { beforeEach, describe, expect, it, vi } from 'vitest';
import { setCacheIdentity } from './identity';
import {
    answeredByServer,
    dropLegacyLibrary,
    readLegacyResponse,
    servedFromLegacy,
} from './legacy';

const stored = new Map<string, unknown>();
let hasStore = true;
const remove = vi.fn(async (_store: string, _key: unknown) => {});
vi.mock('./db', async (importOriginal) => ({
    ...(await importOriginal<typeof import('./db')>()),
    getDb: async () => ({
        objectStoreNames: { contains: () => hasStore },
        get: async (_store: string, key: string) => stored.get(key),
        delete: remove,
    }),
}));
vi.stubGlobal('indexedDB', {});
vi.stubGlobal('IDBKeyRange', {
    bound: (lower: string, upper: string) => ({ lower, upper }),
});

beforeEach(() => {
    stored.clear();
    hasStore = true;
    remove.mockClear();
    setCacheIdentity('ann');
});

describe('readLegacyResponse', () => {
    it('answers with what an older version kept for this user', async () => {
        stored.set('ann:/api/fanfare/brass/pieces/p1', {
            body: '{"title":"Caravan"}',
            contentType: 'application/json',
            cachedAt: 0,
        });
        const response = await readLegacyResponse(
            '/api/fanfare/brass/pieces/p1',
        );
        expect(await response?.json()).toEqual({ title: 'Caravan' });
    });

    it('answers nothing in a database created since', async () => {
        hasStore = false;
        expect(await readLegacyResponse('/api/fanfare/brass')).toBeNull();
    });
});

describe('dropLegacyLibrary', () => {
    it('deletes what was kept of the band, not of a band named alike', async () => {
        await dropLegacyLibrary('brass');
        expect(remove).toHaveBeenCalledWith(
            'responses',
            'ann:/api/fanfare/brass',
        );
        expect(remove).toHaveBeenCalledWith('responses', {
            lower: 'ann:/api/fanfare/brass/',
            upper: 'ann:/api/fanfare/brass/\uffff',
        });
        expect(remove).toHaveBeenCalledTimes(2);
    });
});

describe('servedFromLegacy', () => {
    it('tells an answer kept by an older version until the server answers', async () => {
        stored.set('ann:/api/fanfare/brass', {
            body: '{}',
            contentType: 'application/json',
            cachedAt: 0,
        });
        await readLegacyResponse('/api/fanfare/brass');
        expect(servedFromLegacy('/api/fanfare/brass')).toBe(true);
        answeredByServer('/api/fanfare/brass');
        expect(servedFromLegacy('/api/fanfare/brass')).toBe(false);
    });
});
