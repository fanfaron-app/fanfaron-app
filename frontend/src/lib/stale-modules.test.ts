import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
    fileNamesIn,
    isModuleLoadError,
    rememberLoadedFiles,
    repairAfterModuleError,
} from './stale-modules';

const captureMessage = vi.fn();
const flush = vi.fn(async () => true);
vi.mock('@sentry/sveltekit', () => ({
    captureMessage: (...args: unknown[]) => captureMessage(...args),
    flush: () => flush(),
}));

const ORIGIN = 'https://fanfaron.app';
const CHUNK = `${ORIGIN}/_app/immutable/chunks/CYK5xaGI.js`;
const NODE = `${ORIGIN}/_app/immutable/nodes/33.Dxyz12Ab.js`;
const UNLOADED = `${ORIGIN}/_app/immutable/nodes/9.Bq3rT5uP.js`;
const EXPORT_ERROR =
    "The requested module './CYK5xaGI.js' does not provide an export named 't'";

/** The key Serwist files a build file under: its address and its revision. */
function key(url: string): string {
    return `${url}?__WB_REVISION__=r1`;
}

/** A Cache that lives in memory, keyed as Serwist keys it. */
function memoryCache(urls: string[]): Cache & { urls: Map<string, string> } {
    const entries = new Map(urls.map((url) => [key(url), 'stale']));
    /** The address a key stands for. */
    const id = (request: Request | string) =>
        typeof request === 'string' ? request : request.url;
    return {
        urls: entries,
        keys: async () => [...entries.keys()].map((url) => new Request(url)),
        match: async (request: Request | string) =>
            entries.has(id(request))
                ? new Response(entries.get(id(request)))
                : undefined,
        delete: async (request: Request | string) =>
            entries.delete(id(request)),
        put: async (request: Request | string, response: Response) =>
            void entries.set(id(request), await response.text()),
    } as unknown as Cache & { urls: Map<string, string> };
}

/** What the precache holds for a build file. */
function held(url: string): string | undefined {
    return precache.urls.get(key(url));
}

/** A sessionStorage that lives in memory. */
function memoryStorage(): Pick<Storage, 'getItem' | 'setItem'> {
    const items = new Map<string, string>();
    return {
        getItem: (key) => items.get(key) ?? null,
        setItem: (key, value) => void items.set(key, value),
    };
}

/** A server that answers a fresh copy, or the given response. */
function serve(response?: () => Response): void {
    fetchMock.mockImplementation(async (_url: string, init: RequestInit) =>
        init.cache === 'reload' && response
            ? response()
            : new Response(init.cache === 'reload' ? 'fresh' : '', {
                  headers: { 'content-type': 'text/javascript' },
              }),
    );
}

let precache: ReturnType<typeof memoryCache>;
const reload = vi.fn();
const fetchMock = vi.fn();

beforeEach(() => {
    precache = memoryCache([CHUNK, NODE, UNLOADED]);
    vi.stubGlobal('caches', {
        keys: async () => ['serwist-precache-v2-https://fanfaron.app/'],
        open: async () => precache,
    });
    vi.stubGlobal('performance', {
        getEntriesByType: () => [
            { name: CHUNK },
            { name: NODE },
            { name: `${ORIGIN}/api/me` },
        ],
    });
    vi.stubGlobal('location', { href: `${ORIGIN}/`, origin: ORIGIN, reload });
    vi.stubGlobal('navigator', { onLine: true });
    vi.stubGlobal('sessionStorage', memoryStorage());
    vi.stubGlobal('fetch', fetchMock);
    serve();
    captureMessage.mockClear();
    reload.mockClear();
});

afterEach(() => {
    vi.unstubAllGlobals();
    fetchMock.mockReset();
});

/** Start a repair and wait until it has reloaded the page. */
async function repairUntilReload(error: Error): Promise<void> {
    void repairAfterModuleError(error);
    await vi.waitFor(() => expect(reload).toHaveBeenCalled());
}

describe('module load errors', () => {
    it('recognises what each browser says, and nothing else', () => {
        for (const message of [
            EXPORT_ERROR,
            "The requested module 'https://x/CYK5xaGI.js' doesn't provide an export named: 't'",
            "Importing binding name 't' is not found.",
            'Failed to fetch dynamically imported module: https://x/a.js',
            'error loading dynamically imported module: https://x/a.js',
            'Importing a module script failed.',
        ]) {
            expect(isModuleLoadError(new SyntaxError(message))).toBe(true);
        }
        expect(
            isModuleLoadError(new SyntaxError('Unexpected token < in JSON')),
        ).toBe(false);
        expect(isModuleLoadError('a string')).toBe(false);
    });

    it('reads the file names in a message, dots included', () => {
        expect(
            fileNamesIn(
                "The requested module '../chunks/CYK5xaGI.js' does not provide an export named 't'",
            ),
        ).toEqual(['CYK5xaGI.js']);
        expect(
            fileNamesIn(
                `Failed to fetch dynamically imported module: ${ORIGIN}/_app/immutable/nodes/33.Dxyz12Ab.js`,
            ),
        ).toEqual(['33.Dxyz12Ab.js']);
        expect(fileNamesIn('Importing a module script failed.')).toEqual([]);
    });
});

describe('repair after a module error', () => {
    it('fetches the given file and the loaded ones again past the caches, then reloads', async () => {
        await repairUntilReload(new SyntaxError(EXPORT_ERROR));

        expect(fetchMock).toHaveBeenCalledWith(
            CHUNK,
            expect.objectContaining({ cache: 'reload' }),
        );
        expect(held(CHUNK)).toBe('fresh');
        // Loaded by the page: a file that imports the given one may be the
        // bad copy.
        expect(held(NODE)).toBe('fresh');
        expect(held(UNLOADED)).toBe('stale');
        // The report says what the bad copy held.
        expect(captureMessage.mock.calls[0][1].extra.copies).toEqual({
            [CHUNK]: '200, 0 chars: ""',
        });
    });

    it('fetches the files the page loaded when the message gives none', async () => {
        await repairUntilReload(
            new TypeError('Importing a module script failed.'),
        );

        expect(held(CHUNK)).toBe('fresh');
        expect(held(NODE)).toBe('fresh');
        expect(held(UNLOADED)).toBe('stale');
        // No file given, so nothing to tell about the server.
        expect(captureMessage.mock.calls[0][1].extra.onServer).toBeNull();
    });

    it('says when the server no longer has the given file', async () => {
        // The build kept the name of a file whose imports changed: its cached
        // copy asks for a file of the previous build.
        fetchMock.mockImplementation(async (url: string, init: RequestInit) =>
            url === CHUNK && init.cache === 'reload'
                ? new Response('', { status: 404 })
                : new Response(init.cache === 'reload' ? 'fresh' : '', {
                      headers: { 'content-type': 'text/javascript' },
                  }),
        );

        await repairUntilReload(
            new TypeError(
                `error loading dynamically imported module: ${CHUNK}`,
            ),
        );

        expect(held(NODE)).toBe('fresh');
        expect(held(UNLOADED)).toBe('stale');
        expect(captureMessage.mock.calls[0][1].extra.onServer).toBe(false);
    });

    it('keeps the old copy when the server gives no build file', async () => {
        for (const answer of [
            () => new Response('', { status: 503 }),
            () =>
                new Response('<html>', {
                    headers: { 'content-type': 'text/html' },
                }),
        ]) {
            sessionStorage.setItem('fanfaron.buildRepair', '0');
            reload.mockClear();
            serve(answer);

            await repairUntilReload(new SyntaxError(EXPORT_ERROR));

            expect(held(CHUNK)).toBe('stale');
        }
    });

    it('keeps the precache and shows the error page when the network fails', async () => {
        serve(() => {
            throw new TypeError('Failed to fetch');
        });

        expect(
            await repairAfterModuleError(
                new TypeError('Importing a module script failed.'),
            ),
        ).toBe(false);
        expect(held(CHUNK)).toBe('stale');
        expect(held(NODE)).toBe('stale');
        expect(reload).not.toHaveBeenCalled();
    });

    it('keeps the old copy when the download is cut short', async () => {
        serve(
            () =>
                new Response(
                    new ReadableStream({
                        start: (controller) =>
                            controller.error(new Error('aborted')),
                    }),
                    { headers: { 'content-type': 'text/javascript' } },
                ),
        );

        expect(
            await repairAfterModuleError(new SyntaxError(EXPORT_ERROR)),
        ).toBe(false);
        expect(held(CHUNK)).toBe('stale');
        expect(reload).not.toHaveBeenCalled();
    });

    it('does nothing offline, where the same messages mean no network', async () => {
        vi.stubGlobal('navigator', { onLine: false });

        expect(
            await repairAfterModuleError(
                new TypeError('Importing a module script failed.'),
            ),
        ).toBe(false);
        expect(fetchMock).not.toHaveBeenCalled();
    });

    it('repairs once a minute at most, so it cannot loop', async () => {
        const error = new TypeError('Importing a module script failed.');
        await repairUntilReload(error);

        expect(await repairAfterModuleError(error)).toBe(false);
    });

    it('asks the browser to remember more loaded files', () => {
        const setResourceTimingBufferSize = vi.fn();
        vi.stubGlobal('performance', { setResourceTimingBufferSize });

        rememberLoadedFiles();

        expect(setResourceTimingBufferSize).toHaveBeenCalledWith(1000);
    });

    it('leaves other errors to the error page', async () => {
        expect(await repairAfterModuleError(new Error('Internal Error'))).toBe(
            false,
        );
        expect(fetchMock).not.toHaveBeenCalled();
    });
});
