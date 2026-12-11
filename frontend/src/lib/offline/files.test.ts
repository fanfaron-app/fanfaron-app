import { beforeEach, describe, expect, it, vi } from 'vitest';
import { imageSrc, keyOf, keysToDrop } from './files';

// An in-memory stand-in for the IndexedDB stores the image cache uses.
const stores = new Map<string, Map<string, unknown>>();
let failWrites = false;
const store = (name: string) => {
    if (!stores.has(name)) stores.set(name, new Map());
    return stores.get(name) as Map<string, unknown>;
};
vi.mock('./db', () => ({
    getDb: async () => ({
        get: async (name: string, key: string) => store(name).get(key),
        put: async (name: string, value: unknown, key: string) => {
            if (failWrites)
                throw new DOMException('Quota', 'QuotaExceededError');
            store(name).set(key, value);
        },
        getAll: async (name: string) => [...store(name).values()],
        getAllKeys: async (name: string) => [...store(name).keys()],
    }),
}));

const fetchMock = vi.fn();
vi.stubGlobal('fetch', fetchMock);

beforeEach(() => {
    stores.clear();
    failWrites = false;
    fetchMock.mockReset();
});

const SIGNED = (name: string, signature: string) =>
    `https://s3.example.org/${name}?X-Amz-Expires=21600&X-Amz-Signature=${signature}`;

describe('keyOf', () => {
    it('gives the same key to two signings of one file', () => {
        // The whole offline layer decides what to keep and what to drop by
        // comparing these. A signed URL carries an expiry that turns over on
        // its own, so a key that followed the query string would call a file
        // it already holds a stranger, and delete it.
        const key = keyOf(
            'https://s3.example.org/piece-abc-1234.pdf?X-Amz-Date=20260817T000000Z&X-Amz-Signature=aaa',
        );

        expect(key).toBe(
            keyOf(
                'https://s3.example.org/piece-abc-1234.pdf?X-Amz-Date=20260817T030000Z&X-Amz-Signature=bbb',
            ),
        );
        expect(key).toBe('piece-abc-1234.pdf');
    });

    it('gives the same key to a relative and an absolute form', () => {
        expect(keyOf('/uploads/piece-abc-1234.pdf')).toBe(
            keyOf('https://media.example.org/piece-abc-1234.pdf'),
        );
    });

    it('keeps two different files apart', () => {
        expect(keyOf('/uploads/piece-abc-1234.pdf')).not.toBe(
            keyOf('/uploads/piece-abc-5678.pdf'),
        );
    });

    it('tells a file from its thumbnail', () => {
        expect(keyOf('/uploads/piece-abc-1234.pdf')).not.toBe(
            keyOf('/uploads/piece-abc-1234.pdf.thumb.webp'),
        );
    });
});

describe('keysToDrop', () => {
    it('drops nothing when the same files come back freshly signed', () => {
        // The defect this guards against: the manifest signs its URLs anew, so
        // every file a previous pass stored looks unwanted, is deleted right
        // after being downloaded, and the set reports itself complete over an
        // empty disk. Nothing goes red when that happens — hence this test.
        const held = ['piece-a.pdf', 'piece-b.pdf'];

        expect(
            keysToDrop(held, [
                SIGNED('piece-a.pdf', 'zzz'),
                SIGNED('piece-b.pdf', 'yyy'),
            ]),
        ).toEqual([]);
    });

    it('drops a file the pick no longer wants', () => {
        expect(
            keysToDrop(
                ['piece-a.pdf', 'piece-b.pdf'],
                [SIGNED('piece-a.pdf', 'zzz')],
            ),
        ).toEqual(['piece-b.pdf']);
    });

    it('drops everything when nothing is wanted any more', () => {
        expect(keysToDrop(['piece-a.pdf', 'piece-b.pdf'], [])).toEqual([
            'piece-a.pdf',
            'piece-b.pdf',
        ]);
    });
});

describe('imageSrc', () => {
    const URL_A = '/private-uploads/piece-a.pdf.thumb.webp';

    it('downloads an image once and shows the download', async () => {
        fetchMock.mockResolvedValue(new Response(new Blob(['webp'])));
        const [first, second] = await Promise.all([
            imageSrc(URL_A, true),
            imageSrc(URL_A, true),
        ]);
        expect(fetchMock).toHaveBeenCalledTimes(1);
        expect(first.local).toBe(true);
        expect(first.src).toMatch(/^blob:/);
        expect(second.src).toBe(first.src);
        await vi.waitFor(() =>
            expect(store('blobs').has('piece-a.pdf.thumb.webp')).toBe(true),
        );
    });

    it('shows the download when it cannot be stored', async () => {
        failWrites = true;
        fetchMock.mockResolvedValue(new Response(new Blob(['webp'])));
        const src = await imageSrc(URL_A, true);
        expect(src.local).toBe(true);
        expect(src.src).toMatch(/^blob:/);
    });

    it('lets the image try again after a server error', async () => {
        fetchMock.mockResolvedValue(new Response(null, { status: 503 }));
        expect(await imageSrc(URL_A, true)).toEqual({
            src: URL_A,
            local: false,
        });
    });

    it('downloads when online even while an offline call is pending', async () => {
        fetchMock.mockResolvedValue(new Response(new Blob(['webp'])));
        const [offline, online] = await Promise.all([
            imageSrc(URL_A, false),
            imageSrc(URL_A, true),
        ]);
        expect(offline.local).toBe(false);
        expect(online.local).toBe(true);
    });

    it('shows a stored copy without a download', async () => {
        store('blobs').set('piece-a.pdf.thumb.webp', new Blob(['webp']));
        const src = await imageSrc(URL_A, true);
        expect(fetchMock).not.toHaveBeenCalled();
        expect(src.local).toBe(true);
    });

    it('gives no source when the server does not have the image', async () => {
        fetchMock.mockResolvedValue(new Response(null, { status: 404 }));
        expect(await imageSrc(URL_A, true)).toEqual({ local: false });
    });

    it('falls back to the network URL when the download fails', async () => {
        fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
        expect(await imageSrc(URL_A, true)).toEqual({
            src: URL_A,
            local: false,
        });
    });

    it('gives the network URL without a connection', async () => {
        expect(await imageSrc(URL_A, false)).toEqual({
            src: URL_A,
            local: false,
        });
        expect(fetchMock).not.toHaveBeenCalled();
    });
});
