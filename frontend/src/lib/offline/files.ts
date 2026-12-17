import { Capacitor } from '@capacitor/core';
import { getDb, keepAllSetKey } from './db';
import { getCacheIdentity, isCurrentOwner, requestOwner } from './identity';

// Files kept offline live in a durable, eviction-proof location on native
// (Directory.Data, gone only on uninstall); on the web they go to IndexedDB,
// which is best-effort. Same immutable filename key on both sides.
const NATIVE_DIR = 'offline';

const isNative = () => Capacitor.isNativePlatform();

/** Immutable storage key from a file URL.
 *
 * Strips any query string first so signed URLs (whose expiry rotates) still map
 * to a stable key. Exported because it is the only safe way to ask whether two
 * URLs name the same file: comparing the URLs themselves answers "no" every
 * time the signature turns over, and everything that decides what to keep or
 * drop has to compare on this instead. */
export function keyOf(url: string): string {
    const withoutQuery = url.split('?')[0];
    return withoutQuery.split('/').pop() || url;
}

/**
 * Absolute form of a file URL, for the native downloader.
 *
 * The API returns relative paths (`/uploads/…`) whenever files are served from
 * the app's own origin, which the browser resolves by itself. The native
 * downloader is a separate HTTP client with no notion of the page's origin and
 * rejects them outright ("Invalid server URL was provided"). Absolute URLs —
 * what the S3 backend returns in production — pass through unchanged.
 */
function absoluteUrl(url: string): string {
    return new URL(url, window.location.href).toString();
}

// ---- Web implementation (IndexedDB blobs) ----

// How long a download may go without receiving a single byte. An *idle*
// timeout, not a total one: a five-megabyte part legitimately takes minutes on
// a bad link, and killing it for being slow would be the opposite of the point.
// What has to be caught is the socket that stays open with nothing coming
// through — a phone walking out of coverage — which no amount of waiting
// resolves and which nothing else here would ever notice.
//
// The native side already behaves this way: @capacitor/file-transfer resets its
// readTimeout on every chunk. This is the web half of the same rule, spelled
// out because `fetch` has no such notion.
const DOWNLOAD_IDLE_TIMEOUT = 30_000;

/** The server answered, but not with the file. */
class HttpError extends Error {
    constructor(readonly status: number) {
        super(`download failed: ${status}`);
    }
}

/** Download a URL, giving up if nothing arrives for `DOWNLOAD_IDLE_TIMEOUT`.
 *
 * The body is read chunk by chunk rather than through `res.blob()`, which is
 * the only way to know that something is still coming: a promise for the whole
 * body tells us nothing until it is whole. */
async function fetchWithIdleTimeout(url: string): Promise<Blob> {
    const controller = new AbortController();
    let timer = setTimeout(
        () => controller.abort(new DOMException('Stalled', 'TimeoutError')),
        DOWNLOAD_IDLE_TIMEOUT,
    );
    const restart = () => {
        clearTimeout(timer);
        timer = setTimeout(
            () => controller.abort(new DOMException('Stalled', 'TimeoutError')),
            DOWNLOAD_IDLE_TIMEOUT,
        );
    };
    try {
        const res = await fetch(url, { signal: controller.signal });
        if (!res.ok) throw new HttpError(res.status);
        const type = res.headers.get('content-type') ?? '';
        if (!res.body) return await res.blob();
        const reader = res.body.getReader();
        const chunks: BlobPart[] = [];
        for (;;) {
            const { done, value } = await reader.read();
            if (done) break;
            restart();
            chunks.push(value as BlobPart);
        }
        return new Blob(chunks, { type });
    } finally {
        clearTimeout(timer);
    }
}

async function webSave(key: string, url: string): Promise<void> {
    // Deliberately unauthenticated. Nothing behind these URLs reads a session:
    // public files are anonymous (served from /uploads in dev, from the media
    // domain in production) and private ones carry their own signature in the
    // query string. Sending credentials cross-origin is worse than useless —
    // the media domain answers `Allow-Origin: *`, which a browser refuses to
    // accept on a request in credentials mode, so every fetch failed as CORS.
    await storeBlob(key, await fetchWithIdleTimeout(url));
}

/** Store a downloaded file and its bookkeeping. */
async function storeBlob(key: string, blob: Blob): Promise<void> {
    const db = await getDb();
    await db.put('blobs', blob, key);
    await db.put(
        'blobMeta',
        { size: blob.size, mime: blob.type, lastAccess: Date.now() },
        key,
    );
}

async function webBlob(key: string): Promise<Blob | null> {
    const db = await getDb();
    return (await db.get('blobs', key)) ?? null;
}

async function webRemove(key: string): Promise<void> {
    const db = await getDb();
    await db.delete('blobs', key);
    await db.delete('blobMeta', key);
}

// ---- Native implementation (Capacitor Filesystem + File Transfer) ----

async function nativeSave(key: string, url: string): Promise<void> {
    const { Filesystem, Directory } = await import('@capacitor/filesystem');
    const { FileTransfer } = await import('@capacitor/file-transfer');
    await Filesystem.mkdir({
        path: NATIVE_DIR,
        directory: Directory.Data,
        recursive: true,
    }).catch(() => {});
    const { uri } = await Filesystem.getUri({
        path: `${NATIVE_DIR}/${key}`,
        directory: Directory.Data,
    });
    await FileTransfer.downloadFile({
        url: absoluteUrl(url),
        path: uri,
        // The plugin's own default is a minute; both of these reset on every
        // chunk, so they bound silence rather than slowness. Named here so the
        // two platforms give up at the same point instead of one of them
        // inheriting a number nothing in this repository mentions.
        connectTimeout: DOWNLOAD_IDLE_TIMEOUT,
        readTimeout: DOWNLOAD_IDLE_TIMEOUT,
    });
}

async function nativeUri(key: string): Promise<string | null> {
    const { Filesystem, Directory } = await import('@capacitor/filesystem');
    try {
        await Filesystem.stat({
            path: `${NATIVE_DIR}/${key}`,
            directory: Directory.Data,
        });
        const { uri } = await Filesystem.getUri({
            path: `${NATIVE_DIR}/${key}`,
            directory: Directory.Data,
        });
        return uri;
    } catch {
        return null;
    }
}

async function nativeRemove(key: string): Promise<void> {
    const { Filesystem, Directory } = await import('@capacitor/filesystem');
    await Filesystem.deleteFile({
        path: `${NATIVE_DIR}/${key}`,
        directory: Directory.Data,
    }).catch(() => {});
}

// ---- Public API ----

export interface ViewerSrc {
    src: string;
    /** True when served from local storage rather than the network URL. */
    local: boolean;
    /** Release a blob URL once the consumer is done (web only). */
    revoke?: () => void;
}

/** Download and store a file for offline use (durable on native). */
export async function saveFile(url: string): Promise<void> {
    const key = keyOf(url);
    if (isNative()) await nativeSave(key, url);
    else await webSave(key, url);
}

/** Remove a stored file, by key rather than by URL: what asks for a removal is
 *  the bookkeeping below, which holds keys precisely so a rotating signature
 *  cannot make it lose track of a file it already has. */
export async function removeKey(key: string): Promise<void> {
    if (isNative()) await nativeRemove(key);
    else await webRemove(key);
}

/** Whether a file is available locally. */
export async function hasFile(url: string): Promise<boolean> {
    const key = keyOf(url);
    if (isNative()) return (await nativeUri(key)) !== null;
    return (await webBlob(key)) !== null;
}

/** A src for <img>/<a>: local when stored, else the original URL. */
export async function getViewerSrc(url: string): Promise<ViewerSrc> {
    const key = keyOf(url);
    if (isNative()) {
        const uri = await nativeUri(key);
        return uri
            ? { src: Capacitor.convertFileSrc(uri), local: true }
            : { src: url, local: false };
    }
    const blob = await webBlob(key);
    if (!blob) return { src: url, local: false };
    const src = URL.createObjectURL(blob);
    return { src, local: true, revoke: () => URL.revokeObjectURL(src) };
}

// ---- Opportunistic image cache ----
// Small images (avatars, logos, receipts, and the thumbnails of stored files,
// which are by far the most numerous) are cached best-effort in IndexedDB on
// both platforms — cosmetic and evictable, separate from the durable per-piece
// file store used for sheet music. Bounded by an LRU size cap so it never grows
// without limit; explicitly-kept pieces are never evicted.

const IMAGE_CACHE_CAP = 50 * 1024 * 1024;
const IMAGE_CACHE_TARGET = 40 * 1024 * 1024;
const TOUCH_THROTTLE = 24 * 60 * 60 * 1000;

/** Refresh a blob's lastAccess for LRU, at most once a day to avoid write churn. */
async function touchBlob(key: string): Promise<void> {
    try {
        const db = await getDb();
        const meta = await db.get('blobMeta', key);
        if (!meta) return;
        const now = Date.now();
        if (now - meta.lastAccess < TOUCH_THROTTLE) return;
        await db.put('blobMeta', { ...meta, lastAccess: now }, key);
    } catch {
        // Best-effort bookkeeping.
    }
}

/**
 * Evict least-recently-used cached images until the opportunistic cache is back
 * under the target. On the web the blob store also holds durable piece files, so
 * keys referenced by any offline set are protected from eviction.
 */
async function enforceImageCacheCap(): Promise<void> {
    try {
        const db = await getDb();
        const sets = await db.getAll('offlineSets');
        const protectedKeys = new Set(sets.flatMap((s) => s.keys));
        // getAllKeys and getAll both iterate in ascending key order, so they pair by index.
        const keys = (await db.getAllKeys('blobMeta')) as string[];
        const metas = await db.getAll('blobMeta');
        const entries = keys
            .map((key, i) => ({ key, meta: metas[i] }))
            .filter((e) => !protectedKeys.has(e.key));
        let total = entries.reduce((sum, e) => sum + e.meta.size, 0);
        if (total <= IMAGE_CACHE_CAP) return;
        entries.sort((a, b) => a.meta.lastAccess - b.meta.lastAccess);
        for (const e of entries) {
            if (total <= IMAGE_CACHE_TARGET) break;
            await db.delete('blobs', e.key);
            await db.delete('blobMeta', e.key);
            total -= e.meta.size;
        }
    } catch {
        // Best-effort: eviction must never break a live request.
    }
}

/** Where an image is shown from. `src` is unset when the server does not
 *  have the image. */
export interface ImageSrc {
    src?: string;
    /** True for a local copy, false for the network URL. */
    local: boolean;
}

// One download per image, however many <img> show it at once: a list can
// show the same avatar on every row.
const pendingImages = new Map<string, Promise<ImageSrc>>();

/**
 * The source to show an image from, downloaded once.
 *
 * A stored copy comes first. Otherwise, while online, the image is downloaded,
 * stored for offline use, and shown from the downloaded bytes, so the browser
 * does not download it a second time. Without a connection, or when the
 * download fails on the way, the network URL is the fallback.
 */
export function imageSrc(url: string, online: boolean): Promise<ImageSrc> {
    const key = keyOf(url);
    // Offline and online calls give different answers, so they do not share.
    const pendingKey = `${online}:${key}`;
    let pending = pendingImages.get(pendingKey);
    if (!pending) {
        pending = resolveImage(key, url, online).finally(() =>
            pendingImages.delete(pendingKey),
        );
        pendingImages.set(pendingKey, pending);
    }
    return pending;
}

// What a server answers for an image it does not have.
const MISSING = new Set([404, 410]);

/** Find or download an image. See imageSrc. */
async function resolveImage(
    key: string,
    url: string,
    online: boolean,
): Promise<ImageSrc> {
    const stored = await webBlob(key).catch(() => null);
    if (stored) {
        void touchBlob(key);
        return { src: URL.createObjectURL(stored), local: true };
    }
    if (!online) return { src: url, local: false };
    let blob: Blob;
    try {
        blob = await fetchWithIdleTimeout(url);
    } catch (error) {
        // A missing thumbnail answers 404: asking again from the <img> would
        // get the same answer. Any other failure may pass, so the <img> tries.
        if (error instanceof HttpError && MISSING.has(error.status)) {
            return { local: false };
        }
        return { src: url, local: false };
    }
    // The image shows now. Storing it for offline use does not hold it back.
    void keepImage(key, blob);
    return { src: URL.createObjectURL(blob), local: true };
}

/** Store a downloaded image for offline use, within the cache cap. */
async function keepImage(key: string, blob: Blob): Promise<void> {
    try {
        await storeBlob(key, blob);
        await enforceImageCacheCap();
    } catch {
        // Best-effort: the image still shows, it just will not be offline.
    }
}

/** Local bytes for pdf.js, or null when the file is not stored. */
export async function getBytes(url: string): Promise<Uint8Array | null> {
    const key = keyOf(url);
    if (isNative()) {
        const uri = await nativeUri(key);
        if (!uri) return null;
        const res = await fetch(Capacitor.convertFileSrc(uri));
        return new Uint8Array(await res.arrayBuffer());
    }
    const blob = await webBlob(key);
    if (!blob) return null;
    return new Uint8Array(await blob.arrayBuffer());
}

// ---- Native "open externally / share" staging ----
// A file opened in an external app or shared must live under a FileProvider-
// exposed directory and carry a human-readable name (durable offline files are
// keyed by an opaque content hash). We stage a named copy in the cache dir,
// reusing the offline copy when present (so it works offline) and downloading
// it otherwise.
const SHARED_DIR = 'shared';

/** Strip path separators and reserved characters from a user-facing filename. */
function safeFileName(name: string): string {
    const cleaned = name.replace(/[/\\<>:"|?*]/g, '_').trim();
    return cleaned || 'file';
}

/** Native URI of a cache-staged copy named after `fileName`. Native only. */
export async function localSharableUri(
    url: string,
    fileName: string,
): Promise<string> {
    const { Filesystem, Directory } = await import('@capacitor/filesystem');
    const dest = `${SHARED_DIR}/${safeFileName(fileName)}`;
    await Filesystem.mkdir({
        path: SHARED_DIR,
        directory: Directory.Cache,
        recursive: true,
    }).catch(() => {});
    if (await hasFile(url)) {
        await Filesystem.copy({
            from: `${NATIVE_DIR}/${keyOf(url)}`,
            directory: Directory.Data,
            to: dest,
            toDirectory: Directory.Cache,
        });
    } else {
        const { FileTransfer } = await import('@capacitor/file-transfer');
        const { uri } = await Filesystem.getUri({
            path: dest,
            directory: Directory.Cache,
        });
        await FileTransfer.downloadFile({
            url: absoluteUrl(url),
            path: uri,
            connectTimeout: DOWNLOAD_IDLE_TIMEOUT,
            readTimeout: DOWNLOAD_IDLE_TIMEOUT,
        });
    }
    const { uri } = await Filesystem.getUri({
        path: dest,
        directory: Directory.Cache,
    });
    return uri;
}

// ---- Whole-library "keep all offline" set ----
// A single blanket set per fanfare, holding every part file. Recorded in
// offlineSets so its files are protected from the opportunistic image cache
// eviction.

function keepAllKey(slug: string, user = getCacheIdentity()): string {
    return keepAllSetKey(user, slug);
}

/** Storage keys currently held by the blanket keep-all set (empty when off). */
export async function keepAllKeys(slug: string): Promise<string[]> {
    const db = await getDb();
    const rec = await db.get('offlineSets', keepAllKey(slug));
    return rec?.keys ?? [];
}

/** Record the keep-all set with no file yet, if there is none. On mobile data
 *  the files wait for Wi-Fi, and the band's queries saved meanwhile must
 *  already be spared by the eviction (offline/persister.ts). */
export async function openKeepAll(slug: string): Promise<void> {
    const owner = await requestOwner();
    const db = await getDb();
    if (!owner || !isCurrentOwner(owner)) return;
    const key = keepAllKey(slug, owner.id);
    if ((await db.getKey('offlineSets', key)) !== undefined) return;
    await db.put('offlineSets', { keys: [], savedAt: Date.now() }, key);
}

/**
 * Which of the keys this device holds are no longer wanted.
 *
 * The comparison is on keys, never on the URLs the manifest just handed over.
 * A signed URL carries an expiry that turns over on its own, so the same file
 * described twice reads as two different files: every held file would look
 * unwanted and be deleted right after being downloaded, leaving a set that
 * reports itself complete over an empty disk, and a fresh download of the whole
 * library on every pass. Its own function because that is the line that decides
 * whether a musician still has their sheet music.
 */
export function keysToDrop(held: string[], desiredUrls: string[]): string[] {
    const wanted = new Set(desiredUrls.map(keyOf));
    return held.filter((key) => !wanted.has(key));
}

/** Attempts per file before it is left for the next pass. */
const FILE_ATTEMPTS = 3;

/** Wait `ms`, so a retry lands in a different radio window than the failure. */
function delay(ms: number): Promise<void> {
    return new Promise((resolve) => setTimeout(resolve, ms));
}

/**
 * Download one file, retrying a few times, and say whether it is now held.
 *
 * Returns rather than throws because one file is not the library: a part whose
 * object is missing server-side would otherwise take down every pass forever,
 * and the two hundred files queued behind it with it.
 */
async function saveWithRetry(url: string): Promise<boolean> {
    for (let attempt = 0; attempt < FILE_ATTEMPTS; attempt++) {
        try {
            await saveFile(url);
            return true;
        } catch {
            if (attempt < FILE_ATTEMPTS - 1) await delay(500 * 2 ** attempt);
        }
    }
    return false;
}

/**
 * Reconcile the blanket keep-all set to exactly `desiredUrls`: download any
 * missing file (self-heals evicted ones), drop files no longer wanted, and
 * record the new set. `onProgress` is called after each file is settled.
 *
 * Returns how many files could not be fetched. A pass finishes what it can: on
 * a link that drops every few seconds, abandoning the library at the first
 * casualty means never getting past the same handful of files, while the ones
 * that did arrive stay on disk either way.
 *
 * What is recorded is what is actually held, never what was wanted. The set is
 * read back by `keysToDrop` and by the image cache's eviction guard, so a set
 * claiming a file this device does not have would leave the next pass believing
 * the library complete, and the missing part missing for good.
 */
export async function syncKeepAll(
    slug: string,
    desiredUrls: string[],
    /** Called before the first file and after each one. `last` is the file just
     *  handled, and whether it is now on the device. */
    onProgress?: (
        done: number,
        total: number,
        failed: number,
        last?: { url: string; stored: boolean },
    ) => void,
): Promise<number> {
    // A pass can take minutes: the set it records belongs to the user who
    // started it, and is not recorded if that user signed out meanwhile.
    const owner = await requestOwner();
    const held = await keepAllKeys(slug);

    const stored: string[] = [];
    let done = 0;
    let failed = 0;
    onProgress?.(done, desiredUrls.length, failed);
    for (const url of desiredUrls) {
        const ok = (await hasFile(url)) || (await saveWithRetry(url));
        if (ok) stored.push(keyOf(url));
        else failed += 1;
        done += 1;
        onProgress?.(done, desiredUrls.length, failed, { url, stored: ok });
    }

    for (const key of keysToDrop(held, desiredUrls)) await removeKey(key);

    const db = await getDb();
    if (!owner || !isCurrentOwner(owner)) return failed;
    await db.put(
        'offlineSets',
        { keys: stored, savedAt: Date.now() },
        keepAllKey(slug, owner.id),
    );
    return failed;
}

/** Drop the blanket keep-all set and its files. */
export async function clearKeepAll(slug: string): Promise<void> {
    for (const key of await keepAllKeys(slug)) await removeKey(key);
    const db = await getDb();
    await db.delete('offlineSets', keepAllKey(slug));
}
