import type { Action } from 'svelte/action';
import { get } from 'svelte/store';
import { offline } from '#lib/stores/network.ts';
import { imageSrc, keyOf } from './files';

/**
 * Show an /uploads image from the offline cache when available. Otherwise,
 * while online, download it once, keep it for offline use and show it.
 * Keeps the host <img> and its attributes; only drives `src`.
 */
const LOADING_CLASS = 'image-loading';

// Session cache of resolved sources, keyed by storage key rather than by URL:
// a signed URL rotates on its own, and an entry that cannot be found again is
// an entry that never pays. Resolving a source is async
// (an IndexedDB read, plus a fresh object URL), which leaves a reused <img>
// blank while it settles — visible as a flash when swiping to a neighbour that
// shows the same avatars/logos the outgoing preview just resolved. Caching the
// resolved src lets a repeat show paint synchronously, reusing the already
// decoded blob. The cache OWNS blob-URL lifetime (the action no longer revokes);
// an LRU cap bounds memory. offlineImage never drives the large sheet-music
// files (those go through the PDF viewer), so the cap only ever holds avatars,
// logos and attachment thumbnails.
const CACHE_CAP = 64;
const srcCache = new Map<string, string>();

function remember(key: string, src: string): void {
    srcCache.delete(key);
    srcCache.set(key, src);
    while (srcCache.size > CACHE_CAP) {
        const oldest = srcCache.keys().next().value as string;
        const stale = srcCache.get(oldest);
        srcCache.delete(oldest);
        if (stale?.startsWith('blob:')) URL.revokeObjectURL(stale);
    }
}

export const offlineImage: Action<HTMLImageElement, string> = (node, url) => {
    let current: string | undefined;

    // Skeleton placeholder stays until the browser paints (load) or gives up (error).
    function clearLoading(): void {
        // Re-targeting a reused <img> (below) clears its src, which can fire
        // `error`; ignore that so the skeleton survives until the new source
        // actually loads. A genuinely broken URL still has a src, so it clears.
        if (!node.getAttribute('src')) return;
        node.classList.remove(LOADING_CLASS);
    }
    node.addEventListener('load', clearLoading);
    node.addEventListener('error', clearLoading);

    async function apply(target: string): Promise<void> {
        current = target;
        // Synchronous hit: a source resolved earlier this session paints at once
        // (the browser reuses the decoded blob), so a re-shown image never blanks
        // or flashes the previous one.
        const key = keyOf(target);
        const cached = srcCache.get(key);
        if (cached) {
            srcCache.delete(key);
            srcCache.set(key, cached); // mark most-recently-used
            node.classList.remove(LOADING_CLASS);
            node.src = cached;
            return;
        }
        node.classList.add(LOADING_CLASS);
        // Drop the previously displayed image so a reused <img> shows the skeleton
        // rather than the stale one while the new source resolves. No-op on first
        // mount, where there is no src yet.
        if (node.getAttribute('src')) node.removeAttribute('src');
        // Resolve the source BEFORE assigning src. The image then loads once,
        // from its final source: loading the network URL first and then the
        // local copy downloaded it twice and caused a visible flash.
        const res = await imageSrc(target, !get(offline));
        // A local copy is kept even when a newer target won: other <img> can
        // share it, and the cache owns blob URLs. A network URL is not kept,
        // so the next showing tries again to keep the image offline.
        if (res.local && res.src) remember(key, res.src);
        if (current !== target) return;
        // The server does not have the image. An empty data URL fails without
        // a request, so the <img> fires `error` as it would on the 404.
        node.src = res.src ?? 'data:,';
    }

    apply(url);

    return {
        update(next: string) {
            if (next !== current) apply(next);
        },
        destroy() {
            node.removeEventListener('load', clearLoading);
            node.removeEventListener('error', clearLoading);
            // Blob-URL lifetime is owned by srcCache; nothing to revoke here.
        },
    };
};
