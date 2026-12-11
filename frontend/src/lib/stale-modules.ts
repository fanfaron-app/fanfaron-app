import * as Sentry from '@sentry/sveltekit';

// What browsers say when a file of the build fails to load or to link. Chrome,
// Firefox and Safari word it each their own way. A bare SyntaxError is left out
// on purpose: a bad API answer given to JSON.parse throws one too.
const MODULE_ERROR =
    /dynamically imported module|Importing a module script failed|provide an export named|Importing binding name|Unable to preload CSS/i;

// Where the build files live. Their names carry a hash of their content. Until
// 2026-11-21 nginx told browsers to keep them for a year without asking again,
// and copies kept then can still be in a cache.
const BUILD_DIR = '/_app/immutable/';

// When this tab last repaired, so a repair that does not help cannot turn into
// a reload loop.
const LAST_REPAIR = 'fanfaron.buildRepair';
const REPAIR_GAP_MS = 60_000;

// How long to wait for one build file before giving up the repair.
const FETCH_TIMEOUT_MS = 10_000;

// How many loaded files the browser keeps a record of.
const LOADED_FILES_REMEMBERED = 1000;

// How many build files to fetch at once.
const PARALLEL_FETCHES = 4;

/** Whether an error says that a file of the build failed to load. */
export function isModuleLoadError(error: unknown): boolean {
    return error instanceof Error && MODULE_ERROR.test(error.message);
}

/** The file names in an error message, such as `0.BEQhMXoq.js`. */
export function fileNamesIn(message: string): string[] {
    return [...message.matchAll(/([\w.-]+\.(?:m?js|css))\b/g)].map(
        (match) => match[1],
    );
}

/** The last part of a URL's path. */
function fileName(url: string): string {
    return new URL(url).pathname.split('/').pop() ?? '';
}

/** Whether a URL is a build file of this site. */
function isBuildFile(url: string): boolean {
    const parsed = new URL(url, location.href);
    return (
        parsed.origin === location.origin &&
        parsed.pathname.startsWith(BUILD_DIR)
    );
}

/** What came of fetching a build file again. */
type Outcome = 'fetched' | 'refused' | 'unreachable';

/** A precache, with its keys by the address they stand for. Serwist keys a
 *  file that has a revision as `<url>?__WB_REVISION__=<revision>`. */
interface Precache {
    store: Cache;
    keys: Map<string, Request[]>;
}

/** The address a precache key stands for, without its revision. */
function plainUrl(key: string): string {
    const url = new URL(key);
    url.searchParams.delete('__WB_REVISION__');
    return url.href;
}

/** The service worker's precaches. Empty without a worker or Cache API. */
async function precaches(): Promise<Precache[]> {
    if (typeof caches === 'undefined') {
        return [];
    }
    const names = (await caches.keys()).filter((name) =>
        name.includes('precache'),
    );
    return Promise.all(
        names.map(async (name) => {
            const store = await caches.open(name);
            const keys = new Map<string, Request[]>();
            for (const request of await store.keys()) {
                const url = plainUrl(request.url);
                keys.set(url, [...(keys.get(url) ?? []), request]);
            }
            return { store, keys };
        }),
    );
}

/** The build modules and stylesheets this page has loaded so far. */
function loadedBuildFiles(): string[] {
    return performance
        .getEntriesByType('resource')
        .map((entry) => entry.name)
        .filter((url) => isBuildFile(url) && /\.(m?js|css)$/.test(url));
}

/** Let the browser remember more loaded files than its default of 250, which
 *  API calls fill up in a long session. The repair reads that list to find
 *  the file that is out of date. */
export function rememberLoadedFiles(): void {
    performance.setResourceTimingBufferSize?.(LOADED_FILES_REMEMBERED);
}

/** The build files this tab knows about: the precached ones and the loaded ones. */
function knownBuildFiles(stores: Precache[]): string[] {
    const urls = new Set(loadedBuildFiles());
    for (const { keys } of stores) {
        for (const url of keys.keys()) {
            if (isBuildFile(url)) urls.add(url);
        }
    }
    return [...urls];
}

/** The size and the first characters of the copy the page gets for a URL.
 *
 * `force-cache` takes the copy the page loaded: the worker's precache, or the
 * HTTP cache when the worker does not hold the file. */
async function cachedCopy(url: string): Promise<string> {
    try {
        const response = await fetch(url, { cache: 'force-cache' });
        const text = await response.text();
        return `${response.status}, ${text.length} chars: ${JSON.stringify(text.slice(0, 80))}`;
    } catch (error) {
        return String(error);
    }
}

/** Whether a response is the build file itself, and not an error, a sign-in
 * page or a captive portal's page. */
function isBuildResponse(response: Response): boolean {
    const type = response.headers.get('content-type') ?? '';
    return response.ok && !response.redirected && !type.includes('text/html');
}

/** Fetch a build file from the server again and replace the precached copy.
 *
 * The precached copy has to go first. Otherwise the worker would answer the
 * fetch with it. `cache: 'reload'` then skips the browser's HTTP cache and
 * stores the fresh answer there. When the server gives no usable answer, the
 * old copy goes back into the precache, so a network failure never empties it.
 * Says whether the file came, the server refused it, or could not be reached. */
async function refetch(url: string, stores: Precache[]): Promise<Outcome> {
    const kept: [Cache, Request, Response][] = [];
    for (const { store, keys } of stores) {
        for (const key of keys.get(url) ?? []) {
            const copy = await store.match(key);
            if (copy && (await store.delete(key))) {
                kept.push([store, key, copy]);
            }
        }
    }
    let fresh: Response | undefined;
    let reached = false;
    try {
        const response = await fetch(url, {
            cache: 'reload',
            signal: AbortSignal.timeout(FETCH_TIMEOUT_MS),
        });
        if (isBuildResponse(response)) {
            // Read the whole body here, so a download cut short counts as a
            // failure and the old copy goes back.
            fresh = new Response(await response.blob(), {
                headers: response.headers,
            });
        }
        reached = true;
    } catch {
        // A file that did not come is a file not repaired: the others go on.
    } finally {
        await Promise.all(
            kept.map(([store, key, copy]) =>
                store.put(key, fresh ? fresh.clone() : copy),
            ),
        );
    }
    if (fresh) return 'fetched';
    return reached ? 'refused' : 'unreachable';
}

/** Fetch build files again, a few at a time, so that on a slow link they do
 * not all share the bandwidth and run out of time together. Gives the outcome
 * for each file. */
async function refetchAll(
    urls: string[],
    stores: Precache[],
): Promise<Outcome[]> {
    const queue = [...urls];
    const outcomes: Outcome[] = [];
    const worker = async () => {
        for (let url = queue.shift(); url; url = queue.shift()) {
            outcomes.push(await refetch(url, stores));
        }
    };
    await Promise.all(Array.from({ length: PARALLEL_FETCHES }, worker));
    return outcomes;
}

/** Whether this tab repaired less than a minute ago, and note this attempt. */
function repairedRecently(): boolean {
    try {
        const last = Number(sessionStorage.getItem(LAST_REPAIR) ?? 0);
        if (Date.now() - last < REPAIR_GAP_MS) {
            return true;
        }
        sessionStorage.setItem(LAST_REPAIR, String(Date.now()));
        return false;
    } catch {
        // No storage, so no way to stop a loop: do not repair.
        return true;
    }
}

/** After a build file failed to load, fetch the build files again and reload
 * the page.
 *
 * A precache, or an HTTP cache filled while nginx served build files as
 * `immutable`, can hold a bad copy, for example an empty one. It breaks the app
 * until a hard refresh, and a plain reload reads the same copy again. The bad copy is not always the file the error gives: the
 * build sometimes keeps a file's name when only its imports change, so the
 * cached copy of a file that imports it still asks for a file of the previous
 * build. So this fetches again the files the error gives (Safari gives none)
 * and every build file this page loaded. It reports what it found, then
 * reloads the page.
 *
 * Returns false when the error is something else, when the device is offline,
 * when this tab already repaired a moment ago, when no file could be fetched,
 * or when the storage fails. The
 * error page then shows. Otherwise it never returns: the page reloads. */
export async function repairAfterModuleError(error: unknown): Promise<boolean> {
    // Offline, the same messages only mean the network is gone.
    if (!isModuleLoadError(error) || !navigator.onLine || repairedRecently()) {
        return false;
    }
    try {
        const stores = await precaches();
        const given = new Set(fileNamesIn((error as Error).message));
        const named = knownBuildFiles(stores).filter((url) =>
            given.has(fileName(url)),
        );
        const copies = Object.fromEntries(
            await Promise.all(
                named
                    .slice(0, 3)
                    .map(async (url) => [url, await cachedCopy(url)]),
            ),
        );
        // Null when the error gives no file this tab knows.
        let onServer: boolean | null = null;
        let outcomes: Outcome[] = [];
        try {
            const given = await refetchAll(named, stores);
            if (named.length > 0) {
                onServer = given.every((outcome) => outcome !== 'refused');
            }
            const loaded = loadedBuildFiles().filter(
                (url) => !named.includes(url),
            );
            outcomes = [...given, ...(await refetchAll(loaded, stores))];
        } finally {
            // Sent even when the repair fails: that case needs it most.
            Sentry.captureMessage(
                'Build files fetched again after a load error',
                {
                    level: 'warning',
                    extra: {
                        error: (error as Error).message,
                        // False when the server no longer has a file the error
                        // gives: then a file that imports it was out of date.
                        onServer,
                        files: outcomes.length,
                        unreachable: outcomes.filter(
                            (outcome) => outcome === 'unreachable',
                        ).length,
                        copies,
                    },
                },
            );
            await Sentry.flush(2000);
        }
        // The network is gone: a reload would fail the same way.
        if (
            outcomes.length > 0 &&
            outcomes.every((outcome) => outcome === 'unreachable')
        ) {
            return false;
        }
    } catch {
        // The storage failed: a reload would not help.
        return false;
    }
    location.reload();
    return new Promise<boolean>(() => {});
}
