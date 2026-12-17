import { Capacitor } from '@capacitor/core';
import {
    hashKey,
    type QueryExecuteOptions,
    type QueryKey,
} from '@tanstack/svelte-query';
import { get, writable } from 'svelte/store';
import { apiFetch, apiUrl } from '#lib/api.ts';
import { getConnectionType } from '#lib/capacitor-network.ts';
import { warmList } from '#lib/list-query.ts';
import { activeParam, fetchPiecePage } from '#lib/list-sources.ts';
import { PDF_ASSET_URLS } from '#lib/pdf.ts';
import { pieceIndexOptions } from '#lib/queries/pieces.ts';
import {
    apiQuery,
    fetchFresh,
    persister,
    qk,
    queryClient,
} from '#lib/query.ts';
import { offline } from '#lib/stores/network.ts';
import {
    clearKeepAll,
    keepAllKeys,
    keyOf,
    openKeepAll,
    syncKeepAll,
} from './files';
import { getKeepAll, setKeepAll } from './keep-all';
import { dropLegacyLibrary } from './legacy';
import { hasKeptList, persistedHashes } from './persister';

const INSTRUMENTS_PREFIX = 'offlineInstruments:';
const INACTIVE_PREFIX = 'offlineKeepInactive:';
const INACTIVE_SEEN_PREFIX = 'offlineInactiveSeen:';
const LISTS_SEEN_PREFIX = 'offlineListsSeen:';

type SyncState = 'idle' | 'syncing' | 'blocked' | 'error';

export interface LibraryOfflineState {
    slug: string | null;
    enabled: boolean;
    state: SyncState;
    done: number;
    total: number;
    bytes: number;
    /** Files this pass could not fetch, after retrying each of them. */
    failed: number;
    /** Instruments whose parts are downloaded, or null for every part. */
    instruments: string[] | null;
    /** The running pass, instrument by instrument: files of its parts on the
     *  device out of all of them. A shared part counts for each instrument. */
    perInstrument: Record<string, { done: number; total: number }>;
}

/** UI-facing status of the whole-library offline sync for the active fanfare. */
export const libraryOffline = writable<LibraryOfflineState>({
    slug: null,
    enabled: false,
    state: 'idle',
    done: 0,
    total: 0,
    bytes: 0,
    failed: 0,
    instruments: null,
    perInstrument: {},
});

interface ManifestFile {
    url: string;
    size: number;
    instrument_ids: string[];
}

interface ManifestPiece {
    id: string;
    is_active: boolean;
    /** Absent from a manifest cached before the field existed. */
    updated_at?: string;
    files: ManifestFile[];
}

let reconciling = false;
interface QueuedSync {
    slug: string;
    force: boolean;
}

/** A sync asked for while one was running, caught up by the running pass. */
let pending: QueuedSync | null = null;

/** Hand over the queued request, if any, and clear the slot. */
function takePending(): QueuedSync | null {
    const queued = pending;
    pending = null;
    return queued;
}

/**
 * Instruments whose parts are kept offline. A band writes roughly nine parts
 * per piece and a musician plays one desk, so this is what keeps a phone from
 * downloading nine times what it will ever open.
 *
 * Null when nothing was ever picked here, which on a device that turned the
 * old whole-library switch on means it holds every part.
 */
export async function getOfflineInstruments(
    slug: string,
): Promise<string[] | null> {
    const { Preferences } = await import('@capacitor/preferences');
    const { value } = await Preferences.get({ key: INSTRUMENTS_PREFIX + slug });
    if (value == null) return null;
    try {
        return JSON.parse(value) as string[] | null;
    } catch {
        return null;
    }
}

async function setInstrumentsPref(
    slug: string,
    instruments: string[],
): Promise<void> {
    const { Preferences } = await import('@capacitor/preferences');
    await Preferences.set({
        key: INSTRUMENTS_PREFIX + slug,
        // Sorted so the manifest URL — and therefore its cache key — does not
        // depend on the order the chips were tapped in.
        value: JSON.stringify([...instruments].sort()),
    });
}

/** Whether the parts of the pieces the band no longer plays are kept too. */
export async function getKeepInactive(slug: string): Promise<boolean> {
    const { Preferences } = await import('@capacitor/preferences');
    const { value } = await Preferences.get({ key: INACTIVE_PREFIX + slug });
    return value === '1';
}

async function setKeepInactivePref(slug: string, on: boolean): Promise<void> {
    const { Preferences } = await import('@capacitor/preferences');
    if (on) await Preferences.set({ key: INACTIVE_PREFIX + slug, value: '1' });
    else await Preferences.remove({ key: INACTIVE_PREFIX + slug });
}

/** The pieces the last sync saw as inactive, or null before the first one. */
async function getInactiveSeen(slug: string): Promise<Set<string> | null> {
    const { Preferences } = await import('@capacitor/preferences');
    const { value } = await Preferences.get({
        key: INACTIVE_SEEN_PREFIX + slug,
    });
    if (value == null) return null;
    try {
        return new Set(JSON.parse(value) as string[]);
    } catch {
        return null;
    }
}

async function setInactiveSeen(slug: string, ids: string[]): Promise<void> {
    const { Preferences } = await import('@capacitor/preferences');
    await Preferences.set({
        key: INACTIVE_SEEN_PREFIX + slug,
        value: JSON.stringify([...ids].sort()),
    });
}

/** The version of the piece lists that the last warm saved, or null. */
async function getListsSeen(slug: string): Promise<string | null> {
    const { Preferences } = await import('@capacitor/preferences');
    const { value } = await Preferences.get({ key: LISTS_SEEN_PREFIX + slug });
    return value;
}

async function setListsSeen(slug: string, version: string): Promise<void> {
    const { Preferences } = await import('@capacitor/preferences');
    await Preferences.set({ key: LISTS_SEEN_PREFIX + slug, value: version });
}

/** Whether the device holds the piece lists of a band, as the last warm
 *  saved them. `saved` is the persistedHashes of this pass. */
async function listsKept(slug: string, saved: Set<string>): Promise<boolean> {
    for (const filter of ['active', 'archived', 'all'] as const) {
        if (!saved.has(hashKey(qk.pieceIndex(slug, filter)))) return false;
        if (!activeParam(filter)) continue;
        if (!(await hasKeptList(qk.pieces(slug, '', filter)))) return false;
    }
    return true;
}

/** Delete what an older version of the app kept of the library, once its
 *  queries are all saved: the band, each piece and the lists. */
async function dropLegacyOnceSaved(
    slug: string,
    pieces: ManifestPiece[],
): Promise<void> {
    const saved = await persistedHashes();
    if (!saved.has(hashKey(qk.fanfare(slug)))) return;
    if (pieces.some((p) => !saved.has(hashKey(qk.piece(slug, p.id))))) return;
    if (!(await listsKept(slug, saved))) return;
    await dropLegacyLibrary(slug);
}

/** A fingerprint of what the piece lists show: it changes when a piece is
 *  added, deleted, edited, archived or brought back. */
export async function listsVersion(manifest: ManifestPiece[]): Promise<string> {
    const text = manifest
        .map((p) => `${p.id}:${p.updated_at ?? ''}:${p.is_active}`)
        .sort()
        .join(',');
    try {
        const digest = await crypto.subtle.digest(
            'SHA-256',
            new TextEncoder().encode(text),
        );
        return Array.from(new Uint8Array(digest), (b) =>
            b.toString(16).padStart(2, '0'),
        ).join('');
    } catch {
        // No SubtleCrypto outside a secure context, as on a dev server
        // reached by its LAN address.
        return text;
    }
}

/**
 * Forget everything this device kept for a fanfare: the pick, the switch, the
 * files. Both ways of ending up here go through it — the musician who unticks
 * their last instrument, and the one whose access to the band is gone — so
 * neither can leave a library on disk that nothing in the app still admits to.
 *
 * The pick is written as an empty list rather than removed: an absent key means
 * "every part" for a device that predates the setting, which is the opposite.
 */
async function dropLibrary(slug: string): Promise<void> {
    await setInstrumentsPref(slug, []);
    await setKeepAll(slug, false);
    await setKeepInactivePref(slug, false);
    const { Preferences } = await import('@capacitor/preferences');
    await Preferences.remove({ key: INACTIVE_SEEN_PREFIX + slug });
    await Preferences.remove({ key: LISTS_SEEN_PREFIX + slug });
    libraryOffline.set({
        slug,
        enabled: false,
        state: 'idle',
        done: 0,
        total: 0,
        bytes: 0,
        failed: 0,
        instruments: [],
        perInstrument: {},
    });
    await clearKeepAll(slug);
    await dropLegacyLibrary(slug);
}

function manifestPath(slug: string, instruments: string[] | null): string {
    const base = `/api/fanfare/${slug}/pieces/manifest`;
    // No pick means every part: a device that predates this setting holds the
    // whole library. An empty list cannot be expressed in the query string
    // anyway — the server would read the absent parameter as "no filter" — but
    // it never reaches here, since an empty pick turns the sync off entirely.
    if (!instruments?.length) return base;
    const query = instruments
        .map((id) => `instruments=${encodeURIComponent(id)}`)
        .join('&');
    return `${base}?${query}`;
}

/** A manifest, or why there is none: access is gone, or we simply could not ask.
 *
 * The two have to be told apart. Losing access is the one answer that means the
 * files on this device must go; anything else — a flat network, a 500, a
 * restart mid-deploy — must leave them exactly where they are, because a
 * library is the one thing here that cannot be silently re-downloaded. */
type ManifestResult =
    | { pieces: ManifestPiece[] }
    | { revoked: true }
    | { failed: true };

/**
 * What a manifest response says about this device's right to hold the files.
 *
 * 403 is the API's answer to somebody who is not a musician of this band any
 * more; 404 is a band that is gone, or was never theirs to see. Everything else
 * that is not a success — a 401 on an expired session, a 500, a gateway caught
 * mid-deploy — says nothing about access and must not cost anybody their
 * library. Pulled out of the request so the one line that decides this can be
 * read, and tested, on its own.
 */
export function manifestOutcome(status: number): 'revoked' | 'failed' | 'ok' {
    if (status === 403 || status === 404) return 'revoked';
    if (status < 200 || status >= 300) return 'failed';
    return 'ok';
}

async function fetchManifest(
    slug: string,
    instruments: string[] | null,
): Promise<ManifestResult> {
    try {
        const res = await apiFetch(manifestPath(slug, instruments));
        const outcome = manifestOutcome(res.status);
        if (outcome === 'revoked') return { revoked: true };
        if (outcome === 'failed') return { failed: true };
        const body = await res.json();
        return { pieces: body.pieces as ManifestPiece[] };
    } catch {
        return { failed: true };
    }
}

/** Load a query from the server, even when the copy in memory is fresh, and
 *  save it on the device, for the library kept offline. Rejects when the
 *  server cannot be reached. */
export async function warmQuery<T, TKey extends QueryKey>(
    options: QueryExecuteOptions<T, Error, T, T, TKey>,
): Promise<void> {
    await fetchFresh({ ...options, staleTime: 0 });
    await persister.persistQueryByKey(options.queryKey, queryClient);
}

/** The detail request the piece page issues. */
function detailPath(slug: string, id: string): string {
    return `/api/fanfare/${slug}/pieces/${id}`;
}

/** The query of a piece's detail, as the piece page loads it. */
function detailOptions(slug: string, id: string) {
    return {
        queryKey: qk.piece(slug, id),
        queryFn: () => apiQuery(detailPath(slug, id)),
    };
}

/** Save a piece's detail on the device, so it opens offline even if never
 *  opened. */
async function warmDetail(slug: string, id: string): Promise<void> {
    try {
        await warmQuery(detailOptions(slug, id));
    } catch {
        // Best-effort: metadata warming must never abort the file sync.
    }
}

/**
 * Save the lists of pieces on the device, so the library is browsable
 * offline: the indexes of the reader (the switcher, the sheet that adds tunes
 * to a setlist) and every page of the lists of the master pane. With the
 * queries the UI runs, so that it restores them. `version` is the
 * listsVersion of the manifest.
 */
async function warmPieceLists(slug: string, version: string): Promise<void> {
    let complete = true;
    for (const filter of ['active', 'archived', 'all'] as const) {
        try {
            await warmQuery(pieceIndexOptions(slug, filter));
        } catch {
            // The lists below are warmed even when this fails.
            complete = false;
        }
        // The list shows the active pieces or the archives. Every piece
        // only shows in a search, which needs the network.
        if (!activeParam(filter)) continue;
        try {
            await warmList(qk.pieces(slug, '', filter), (token) =>
                fetchPiecePage(slug, '', filter, token),
            );
        } catch {
            complete = false;
        }
    }
    // Once all saved, the next passes skip them until a piece changes.
    if (complete) await setListsSeen(slug, version);
}

/**
 * Load the persisted preference into the store. Merges into an existing entry
 * for the same fanfare so it never clobbers an in-flight sync started by a
 * concurrent reconcile.
 */
export async function initLibrary(slug: string): Promise<void> {
    const enabled = await getKeepAll(slug);
    const instruments = await getOfflineInstruments(slug);
    libraryOffline.update((s) =>
        s.slug === slug
            ? { ...s, enabled, instruments }
            : {
                  slug,
                  enabled,
                  state: 'idle',
                  done: 0,
                  total: 0,
                  bytes: 0,
                  failed: 0,
                  instruments,
                  perInstrument: {},
              },
    );
}

/**
 * Each instrument's files, and how many of them the device already holds. An
 * instrument kept whole starts complete, so it shows no progress at all. A part
 * written for several instruments counts for each of them.
 */
export function countByInstrument(
    files: { url: string; instrumentIds: string[] }[],
    held: (url: string) => boolean,
): LibraryOfflineState['perInstrument'] {
    const counts: LibraryOfflineState['perInstrument'] = {};
    for (const file of files) {
        for (const id of file.instrumentIds) {
            let entry = counts[id];
            if (!entry) {
                entry = { done: 0, total: 0 };
                counts[id] = entry;
            }
            entry.total += 1;
            if (held(file.url)) entry.done += 1;
        }
    }
    return counts;
}

/**
 * Put pdf.js's own fonts, colour profiles and codecs on the device.
 *
 * Without this, keeping the library offline downloads the parts but not what
 * draws them: pdf.js asks for a standard font or a codec at *render* time, and
 * only the ones a given document turns out to need. Someone who ticked an
 * instrument, let the library come down and opened nothing would reach the gig
 * with blank glyphs — the one case the setting exists for.
 *
 * ~900 kB, once, and only on the web: the packaged app carries these files in
 * its own bundle, so there is nothing to fetch and no worker to hold it. The
 * service worker's cache-first route on /pdfjs/ is what makes the copy durable,
 * which also makes every pass after the first one free.
 */
async function warmRenderer(): Promise<void> {
    if (Capacitor.isNativePlatform()) return;
    await Promise.all(
        PDF_ASSET_URLS.map((url) => fetch(url).catch(() => undefined)),
    );
}

/**
 * One sync pass: read the pick, fetch the manifest, warm the metadata of the
 * pieces that need it and the renderer's own assets, then bring the files in
 * line. On mobile data, unless `force`, only the metadata: the files wait for
 * Wi-Fi, but the pieces open offline meanwhile.
 */
async function runPass(slug: string, opts: { force?: boolean }): Promise<void> {
    const blocked = !opts.force && (await getConnectionType()) === 'cellular';
    if (blocked) {
        libraryOffline.update((s) => ({
            ...s,
            enabled: true,
            state: 'blocked',
        }));
    }

    const instruments = await getOfflineInstruments(slug);
    const result = await fetchManifest(slug, instruments);

    // Access is gone: the sheet music this device holds was downloaded on the
    // strength of a membership that no longer exists, and the app has no other
    // moment to notice — nothing else ever asks the server about a band it can
    // no longer see. So this is where a kept library dies with what allowed it.
    if ('revoked' in result) {
        await dropLibrary(slug);
        return;
    }
    if ('failed' in result) {
        // Blocked stays blocked: the files would wait for Wi-Fi anyway.
        if (!blocked) {
            libraryOffline.update((s) => ({
                ...s,
                enabled: true,
                state: 'error',
            }));
        }
        return;
    }
    // The library may have been turned off while the manifest came: its set
    // must not come back.
    if (!(await getKeepAll(slug))) return;
    await openKeepAll(slug);

    // Every piece keeps its metadata, so an inactive one still opens and says
    // its parts are not here. Only its files stay off the device.
    const keepInactive = await getKeepInactive(slug);
    // A piece set aside or brought back moves no file, so nothing below would
    // notice it: its saved detail would keep its old state offline. The ids
    // seen last time tell which pieces flipped.
    const inactive = result.pieces.filter((p) => !p.is_active).map((p) => p.id);
    const seen = await getInactiveSeen(slug);
    const flipped = new Set(
        seen === null
            ? []
            : [
                  ...inactive.filter((id) => !seen.has(id)),
                  ...[...seen].filter((id) => !inactive.includes(id)),
              ],
    );
    const manifest = result.pieces.map((p) =>
        p.is_active || keepInactive ? p : { ...p, files: [] },
    );
    // Keys, not URLs: a signed URL rotates, so comparing the manifest's URLs to
    // the ones a previous pass recorded would call every file new every time —
    // re-warming the whole library and re-listing it on each pass.
    const prior = new Set(await keepAllKeys(slug));
    const desired = manifest.flatMap((p) => p.files.map((f) => apiUrl(f.url)));
    const bytes = manifest.reduce(
        (sum, p) => sum + p.files.reduce((s, f) => s + f.size, 0),
        0,
    );

    // A piece needs its metadata warmed when its detail is not saved — which
    // an instrument filter makes common, since a piece with no part for our
    // desk carries no file to key off — or when it flipped. With the files, also when it
    // holds a file we don't have yet (new piece, or edited piece whose files
    // changed). Not on mobile data: no file comes then, and every piece would
    // be warmed again on each pass until Wi-Fi.
    const saved = await persistedHashes();
    const toWarm = manifest.filter(
        (p) =>
            !saved.has(hashKey(qk.piece(slug, p.id))) ||
            flipped.has(p.id) ||
            (!blocked && p.files.some((f) => !prior.has(keyOf(apiUrl(f.url))))),
    );
    // The lists are saved again only when a piece changed since the last
    // time they were, on mobile data too.
    // Their copies too: a sign-out, or a new shape of the API, drops them.
    const version = await listsVersion(result.pieces);
    const listsStale =
        (await getListsSeen(slug)) !== version ||
        !(await listsKept(slug, saved));

    if (blocked) {
        if (listsStale) await warmPieceLists(slug, version);
        for (const p of toWarm) await warmDetail(slug, p.id);
        await setInactiveSeen(slug, inactive);
        await dropLegacyOnceSaved(slug, result.pieces);
        return;
    }

    // Only the picked instruments get a progress: a part shared with one that
    // is not picked must not light up that one's row. A manifest cached before
    // the field existed can still be served on a 304, hence the fallback.
    const files = manifest.flatMap((p) =>
        p.files.map((f) => ({
            url: apiUrl(f.url),
            instrumentIds: (f.instrument_ids ?? []).filter(
                (id) => instruments === null || instruments.includes(id),
            ),
        })),
    );
    // What is on the device: the files recorded by the last pass, then each one
    // this pass stores. The progress is always counted from this one set.
    const onDevice = new Set(
        files.filter((f) => prior.has(keyOf(f.url))).map((f) => f.url),
    );
    const perInstrument = countByInstrument(files, (url) => onDevice.has(url));

    libraryOffline.set({
        slug,
        enabled: true,
        state: 'syncing',
        done: 0,
        total: desired.length,
        bytes,
        failed: 0,
        instruments,
        perInstrument,
    });

    if (listsStale) await warmPieceLists(slug, version);
    for (const p of toWarm) await warmDetail(slug, p.id);
    await setInactiveSeen(slug, inactive);
    await dropLegacyOnceSaved(slug, result.pieces);
    await warmRenderer();

    const failed = await syncKeepAll(
        slug,
        desired,
        (done, total, failing, last) => {
            if (last?.stored) onDevice.add(last.url);
            libraryOffline.update((s) => ({
                ...s,
                done,
                total,
                failed: failing,
                perInstrument: countByInstrument(files, (url) =>
                    onDevice.has(url),
                ),
            }));
        },
    );

    // A pass that lost a few files still ran to the end: what is left undone
    // is what the next pass picks up, and `hasFile` keeps it from re-fetching
    // everything that did land.
    libraryOffline.update((s) => ({ ...s, state: 'idle', failed }));
}

/**
 * Bring the local library in line with the server. No-op when the preference is
 * off or the device is offline. On cellular the files stay blocked unless
 * `force`, so automatic syncs spend mobile data only on the metadata.
 *
 * A call landing on a running sync is queued rather than dropped: ticking an
 * instrument mid-download would otherwise leave a chip ticked over files that
 * never came, since the pick is written to the preferences either way. The
 * running pass loops once more and re-reads the pick, so any number of
 * instruments ticked meanwhile are caught up in a single extra pass.
 */
export async function reconcile(
    slug: string,
    opts: { force?: boolean } = {},
): Promise<void> {
    if (reconciling) {
        pending = { slug, force: pending?.force || opts.force === true };
        return;
    }
    if (get(offline)) return;
    if (!(await getKeepAll(slug))) return;

    reconciling = true;
    try {
        let next: QueuedSync | null = { slug, force: opts.force === true };
        while (next) {
            await runPass(next.slug, { force: next.force });
            const queued = takePending();
            // Even after a pass that gave up on the files: a piece edited
            // meanwhile must reach the metadata kept offline. Little is
            // fetched again when nothing else changed.
            next =
                queued && !get(offline) && (await getKeepAll(queued.slug))
                    ? queued
                    : null;
        }
    } catch {
        libraryOffline.update((s) => ({ ...s, enabled: true, state: 'error' }));
    } finally {
        reconciling = false;
        pending = null;
    }
}

/**
 * Ask the browser to shield stored data from eviction under disk pressure.
 *
 * Deliberately tied to the moment the user asks for a library to be kept: this
 * is the only thing the app stores that it cannot silently re-download, and
 * Firefox answers with a permission popup — one that means nothing to someone
 * who has just opened the app. Chromium and Safari never prompt, they decide
 * from how much the user has engaged with the site, so asking on first load
 * also asks at the moment least likely to get a yes.
 *
 * Not awaited: the popup may sit unanswered forever, and the download must not
 * wait on it. A refusal costs nothing more than what the browser already does
 * to everything else we cache.
 */
function requestPersistentStorage(): void {
    void navigator.storage?.persist?.();
}

/**
 * Keep the parts of inactive pieces on this device too, or let them go. The
 * next sync downloads them or reclaims their space.
 */
export async function setKeepInactive(
    slug: string,
    on: boolean,
    opts: { force?: boolean } = {},
): Promise<void> {
    await setKeepInactivePref(slug, on);
    await reconcile(slug, opts);
}

/**
 * Set which instruments' parts live on this device — the one entry point, and
 * the on/off of the whole feature: an empty pick clears it. There is no
 * separate switch, so the picked instruments cannot claim a library is kept
 * while nothing is stored. Files that fall out of the pick are dropped by the
 * sync, so this both downloads and reclaims space.
 */
export async function setOfflineInstruments(
    slug: string,
    instruments: string[],
    opts: { force?: boolean } = {},
): Promise<void> {
    await setInstrumentsPref(slug, instruments);
    if (instruments.length === 0) {
        await dropLibrary(slug);
        return;
    }
    await setKeepAll(slug, true);
    requestPersistentStorage();
    libraryOffline.update((s) => ({ ...s, slug, enabled: true, instruments }));
    await reconcile(slug, opts);
}
