import { beforeEach, expect, test, vi } from 'vitest';
import { clearCache } from './cache';

const clear = vi.fn(async (_store: string) => {});
vi.mock('./db', async (importOriginal) => ({
    ...(await importOriginal<typeof import('./db')>()),
    getDb: async () => ({ clear, objectStoreNames: { contains: () => true } }),
}));
vi.stubGlobal('indexedDB', {});

beforeEach(() => {
    clear.mockClear();
});

test('clearCache wipes every store of the offline database', async () => {
    await clearCache();
    expect(clear.mock.calls.map(([store]) => store).sort()).toEqual([
        'blobMeta',
        'blobs',
        'offlineSets',
        'queries',
        'responses',
    ]);
});
