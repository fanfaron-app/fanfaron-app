// Shared TanStack Query setup. This is a static SPA (ssr = false), so a
// module-level QueryClient is a single instance per browser tab. apiFetch stays
// underneath every query, so Bearer auth and Accept-Language keep working
// transparently.
//
// ---------------------------------------------------------------------------
// What lives in a query, and what deliberately does not
// ---------------------------------------------------------------------------
// IN: section lists, item details, the musician roster, the instrument list, the
// form pickers that read those same collections, and the desktop "is this
// section empty" probes. Anything read by more than one screen belongs here, so
// one invalidation refreshes every consumer.
//
// A query read in more than one place is defined once, as queryOptions in
// $lib/queries/: its key, how to fetch it and the type of its data together.
// Screens spread it into createQuery and add what is theirs (`enabled`). Its
// `queryKey` carries the data type, so `setQueryData` on it is checked.
//
// A write is a mutation that declares what it changes in `meta.invalidates`.
// A write sent from more than one screen is defined once, as mutationOptions
// in $lib/mutations/, and `writeJson` there sends it. Screens spread it and
// add what is theirs: the keys they invalidate, an optimistic update, the
// message of a failure.
//
// OUT, on purpose:
//   - `auth` (stores/auth.ts) — owns the 401 handling, the 24h TTL and the
//     offline profile fallback; `auth.check(true)` stays the refresh path for
//     the user's bands and profile. The band context of the layout (band,
//     own membership, instruments) is `qk.fanfare`: a write that changes it
//     declares it in `meta.invalidates`.
//   - `config` / `badges` — singletons with their own load-once / refresh
//     semantics.
//   - drag & drop orders — svelte-dnd-action emits a `consider` per frame; the
//     transient order has to stay local.
//   - the manifest of `offline/library.ts` — an instruction to sync, not data a
//     screen shows.
//   - writes that stay plain requests: the account's own (sign-in, profile,
//     account identity, avatar, band creation), which `auth.check(true)` refreshes;
//     the push subscription and the saved language; and the field autosaves, whose queue and retries AutoSaver owns.
//
// Two traps, each hit more than once while migrating:
//   1. An $effect that both READS and WRITES the same state re-triggers itself
//      (that was the members request loop). Read the trigger, then `untrack` the
//      rest — or keep the bookkeeping in a plain non-reactive `let`.
//   2. An $effect that seeds something the user also edits (a form field, a
//      combobox's narrowed list) must seed ONCE, guarded by a plain `let`, or a
//      background refetch overwrites what they are typing.
//
// Queries are saved on the device (offline/persister.ts). A query with no data
// in memory shows its saved copy at once, and refreshes it from the server. A
// screen that watches the query shows the refresh when it lands. Code that
// reads the data once does not: it keeps a copy that may be days old. So:
//   - A form seeded once never starts from a saved copy: it would send the old
//     values back and undo the changes made since. It waits for the server:
//     its load uses fetchDetail, its page reads the query through serverData,
//     or its load asks the server for the band context (settings/identity).
//   - A load that reads a query once checks the copy in the background and
//     reruns when it changed, as the band context does (fanfare-context.ts).
//
// Which helper reads a query, by what the screen does with the data:
//   - Shows it, and follows its refresh: startDetail in the load, then
//     createDetailQuery (or createQuery) in the page. loadDetail for a swipe
//     preview. Offline, any copy.
//   - Seeds a form once: fetchDetail in the load, or serverData and
//     serverDataFailed on the page's query. loadBand(slug, true, true) for the
//     band context. Only what the server sent in this session.
//   - Reads it once, outside a query's lifecycle (a short link, a probe):
//     fetchServerFirst. The server first, then any copy.
//   - Keeps it for the library kept offline: warmQuery (offline/library.ts).
// fetchFresh is a queryClient.query that never answers with a copy
// restored from the device: fetchDetail, warmQuery and the band context use
// it. restoredFromDevice tells such a copy apart.
import {
    hashKey,
    MutationCache,
    notifyManager,
    onlineManager,
    QueryClient,
    type QueryExecuteOptions,
    type QueryKey,
    skipToken,
} from '@tanstack/svelte-query';
import { get } from 'svelte/store';
import { apiFetch } from '#lib/api.ts';
import { apiErrorMessage, WriteError } from '#lib/errors.ts';
import type { PieceFilter } from '#lib/list-sources.ts';
import { servedFromLegacy } from '#lib/offline/legacy.ts';
import {
    createQueryPersister,
    forgetPersisted,
    restoredFromDevice,
} from '#lib/offline/persister.ts';
import { offline } from '#lib/stores/network.ts';

declare module '@tanstack/svelte-query' {
    interface Register {
        queryMeta: {
            /** False keeps the query off the device, such as the
             *  suggestions shown while typing. */
            persist?: boolean;
        };
        mutationMeta: {
            /** Queries a write makes stale. Once it succeeds they are marked
             *  stale before the mutation's own onSuccess runs; the ones on
             *  screen refetch in the background. */
            invalidates?: readonly QueryKey[];
        };
    }
}

// ---- Retrying ----
// A flaky link is not an offline one, and telling them apart is the whole point
// of what follows. Two retries, on the failures another attempt can plausibly
// fix: a 5xx or a network-level throw, never a 4xx, which is the server stating
// a fact about the request.
//
// The subtlety is that a retry has to be allowed to *run*. TanStack pauses one
// while it believes we are offline — `canContinue` in query-core's retryer
// exempts `networkMode: 'always'` and nothing else, `offlineFirst` included —
// and a paused retryer's promise never settles. That is why reads below declare
// `always`: a failed request flips our own reachable flag, which is what feeds
// TanStack's onlineManager, so *every* network throw took the pausing branch and
// the second attempt this count promises never happened. What happened instead
// was a wait with no end — measured offline on a list nobody had cached, five
// skeleton rows at four seconds and the same five at fifteen; and on a detail,
// a navigation that never completed, 25 s with the pane on the previous item.
//
// Retrying against a radio that is off costs three fast failures and about a
// second and a half, and then the screen can say so. That is the trade this
// makes: a bounded wait everywhere, rather than a silent one that outlasts the
// user's patience.
const MAX_RETRIES = 2;

/**
 * Whether a failed query is worth attempting again.
 *
 * Only the failures another attempt could plausibly fix. A 4xx is the server
 * stating a fact about the request — absent, forbidden, malformed — and asking
 * twice more only delays the error the screen has to show anyway. A 5xx or a
 * network-level throw says nothing about the request itself, and those are the
 * ones a second radio window resolves.
 */
export function retryQuery(failureCount: number, error: Error): boolean {
    if (failureCount >= MAX_RETRIES) return false;
    if (error instanceof ApiError || error instanceof WriteError) {
        return error.status >= 500;
    }
    return true;
}

/**
 * Backoff for a request someone is waiting in front of.
 *
 * TanStack's own default climbs to thirty seconds, which is right for a
 * background refetch and far too long for a list that is holding up a screen:
 * past a few seconds the user has already decided the app is broken.
 */
function retryDelay(failureCount: number): number {
    return Math.min(500 * 2 ** failureCount, 4_000);
}

/** Saves the queries on the device (see the top of this file). */
export const persister = createQueryPersister(() =>
    queryClient.getQueryCache(),
);

export const queryClient = new QueryClient({
    // One place turns what a write declares in `meta.invalidates` into
    // invalidations, so a screen states what it changes rather than how to
    // refresh it.
    mutationCache: new MutationCache({
        onSuccess: async (_data, _variables, _context, mutation) => {
            const keys = mutation.meta?.invalidates ?? [];
            // A read sent before the write would answer with the old data and
            // clear the invalidation: cancel it first. Only a query that has
            // data goes back to it. A first load has nothing to go back to: a
            // cancel would fail the page that is waiting for it.
            await Promise.all(
                keys.map((queryKey) =>
                    queryClient.cancelQueries({
                        queryKey,
                        predicate: (query) => query.state.data !== undefined,
                    }),
                ),
            );
            // Not awaited: the declared queries are marked stale at once, and
            // the ones on screen refetch in the background instead of holding
            // the mutation's own onSuccess (a page that navigates away).
            for (const queryKey of keys) {
                void queryClient.invalidateQueries({ queryKey });
            }
        },
    }),
    defaultOptions: {
        queries: {
            // A short freshness window is enough to dedupe hover-preloads and
            // repeated visits without serving obviously stale data.
            staleTime: 30_000,
            gcTime: 5 * 60_000,
            retry: retryQuery,
            retryDelay,
            // Run regardless of what we believe about the network, and — the
            // reason this is not `offlineFirst` — keep running the retries.
            // Offline, the screen keeps the copy saved on the device; with no
            // copy, the attempts run out and it gets an error it can render
            // instead of a promise that never settles.
            networkMode: 'always',
            // Coming back to the app refreshes the screens on show whose data
            // is older than staleTime: a musician who reopens the app an hour
            // later sees today's answers, not the ones of an hour ago. Coming
            // back means the page becoming visible again; in the Android app,
            // the app becoming active (capacitor-app.ts).
            refetchOnWindowFocus: true,
            // The root layout refreshes the screens when the network or the
            // server comes back, with a cooldown (routes/+layout.svelte). A
            // refetch here would skip that cooldown. When one endpoint fails
            // while the server answers, the probe finds the server, the
            // endpoint fails again, and the app went offline every 2 s.
            refetchOnReconnect: false,
            persister: persister.persisterFn,
        },
        mutations: {
            // Writes keep the pause, where it is the point rather than a trap:
            // nothing is waiting on the promise (the button has already moved on
            // optimistically), so a tap that goes out as the radio dies is held
            // and replayed rather than asked for again.
            networkMode: 'offlineFirst',
            // Writes stay at zero by default, and it is not an oversight: a
            // replayed creation creates twice, and a request that failed
            // without an answer gives no way to tell "never arrived" from
            // "arrived and the reply was lost". Only the writes that can state
            // their own idempotence opt in, through `idempotentRetry` below.
            retry: 0,
        },
    },
});

/**
 * Retry options for a write that may safely be sent twice.
 *
 * Spread into a `createMutation` whose request is idempotent — a PUT that sets
 * a value rather than appending one — so it survives the lost burst instead of
 * asking the user to tap again. Everything a POST creates is excluded by
 * construction: this has to be opted into per mutation.
 */
export const idempotentRetry = {
    retry: retryQuery,
    retryDelay,
} as const;

// Drive TanStack's online state from our own connectivity store, which reflects
// both OS events and real fetch outcomes (navigator.onLine misses "server down
// while the device still reports online").
// Screens read the state of a query or a write in a microtask, not in a
// timeout. With the default timeout, `isPending` was still false right after
// `mutate()`: browsers handle input before timers, so a quick second tap went
// through a guard such as `disabled={mutation.isPending}` and sent the
// write twice.
notifyManager.setScheduler(queueMicrotask);

onlineManager.setEventListener((setOnline) =>
    offline.subscribe((isOffline) => setOnline(!isOffline)),
);

/** Thrown by apiQuery on a non-ok HTTP status. Carries the status so a load
 * function can tell apart "not found / forbidden" (redirect) from a network
 * failure (offline). A network failure throws the raw fetch error instead.
 * Also carries the response body, so a refusal is shown from its code. */
export class ApiError extends Error {
    constructor(
        readonly status: number,
        readonly body: unknown = null,
    ) {
        super(`Request failed with status ${status}`);
        this.name = 'ApiError';
    }
}

/** Thrown by a load that must not start from a copy kept on the device, when
 *  that is all the server's absence leaves. The app handles it like a lost
 *  network: it is not an ApiError. */
export class DeviceCopyError extends Error {
    constructor() {
        super('Only a copy kept on the device');
        this.name = 'DeviceCopyError';
    }
}

/** The message for a failed query: the message of the refusal's code, or
 *  `fallback` when it carries none or never got an answer. */
export function queryErrorMessage(
    err: unknown,
    fallback: () => string,
): string {
    return err instanceof ApiError
        ? apiErrorMessage(err.body, fallback)
        : fallback();
}

/** Standard query function: fetch through apiFetch, throw on a non-ok status so
 * TanStack surfaces it as an error. */
export async function apiQuery<T>(path: string): Promise<T> {
    const res = await apiFetch(path);
    if (!res.ok) {
        throw new ApiError(res.status, await res.json().catch(() => null));
    }
    return res.json() as Promise<T>;
}

/** What serverData reads of a query. */
interface ServerDataQuery<T> {
    readonly data: T | undefined;
    readonly isFetching: boolean;
    readonly isError: boolean;
}

/**
 * The data of a query, for a form seeded from it once. Undefined while the
 * data is a copy restored from the device that the server has not confirmed,
 * even offline: the form would send the old values back.
 *
 * Read it in an effect or a derived: it reruns when the refresh ends.
 */
export function serverData<T>(
    query: ServerDataQuery<T>,
    queryKey: QueryKey,
): T | undefined {
    // Read so that the caller reruns when the refresh ends: the server may
    // answer the same data, and then only the mark changes.
    void query.isFetching;
    return restoredFromDevice(hashKey(queryKey)) ? undefined : query.data;
}

/** Whether a form read through serverData cannot start: the server could not
 *  be reached, and there is no data or only a copy restored from the device.
 *  The page shows the failure, with a retry. */
export function serverDataFailed<T>(
    query: ServerDataQuery<T>,
    queryKey: QueryKey,
): boolean {
    const { data, isFetching, isError } = query;
    if (!isError || isFetching) return false;
    return data === undefined || restoredFromDevice(hashKey(queryKey));
}

/**
 * queryClient.query that never answers with a copy restored from the device: given
 * one, it waits for the server's answer. Rejects when the server cannot be
 * reached.
 *
 * Pass the query's own options and nothing else. A query keeps the last
 * options it was fetched with, and its later refreshes use them: a
 * `persister: undefined` passed here would stop them saving the data.
 */
export async function fetchFresh<T, TKey extends QueryKey>(
    options: QueryExecuteOptions<T, Error, T, T, TKey>,
): Promise<T> {
    const data = await queryClient.query(options);
    if (!restoredFromDevice(hashKey(options.queryKey))) return data;
    // Joins the refresh of the copy, when it has started.
    return queryClient.query({ ...options, staleTime: 0 });
}

/** queryClient.query helper for load functions: serves the cache while fresh (so a
 * repeat hover-preload no longer refetches) and throws ApiError on a non-ok
 * status so the load can redirect vs error(503). Returns the untyped shape, so
 * a +page.svelte can keep consuming `data.x` before it moves to createQuery.
 *
 * Never the copy saved on the device: the edit pages seed their form from it
 * once, and saving a form seeded from an old copy would undo the changes made
 * since. When the server cannot be reached, the copy the server sent in this
 * session, as serverData; with none, the load fails.
 *
 * Every awaited fetch in a load belongs here rather than in a queryClient.query of its
 * own, so that one place keeps the query options — `retryQuery` above is what
 * guarantees the promise settles at all. */
export async function fetchDetail(
    queryKey: QueryKey,
    path: string,
    // biome-ignore lint/suspicious/noExplicitAny: mirrors the previous response.json() shape during migration
): Promise<any> {
    let data: unknown;
    try {
        data = await fetchFresh({ queryKey, queryFn: () => apiQuery(path) });
    } catch (error) {
        if (error instanceof ApiError) throw error;
        const copy = queryClient.getQueryData(queryKey);
        if (copy === undefined || restoredFromDevice(hashKey(queryKey))) {
            throw error;
        }
        return copy;
    }
    // What an older version of the app kept, for a server out of reach.
    if (servedFromLegacy(path)) throw new DeviceCopyError();
    return data;
}

/** Load a query from the server and save the answer on the device. Only
 *  when the server cannot be reached, the data in memory, else the copy saved
 *  on the device. For a load that reads the answer once: a copy shown at once
 *  would never be corrected by its refresh. Rejects on a refusal, and offline
 *  with no copy.
 *
 *  The request runs outside the query, so a restore in flight is never taken
 *  for the server's answer, and the query keeps its own options.
 *
 *  One attempt, as a plain request. A retry that lands once an outage is over
 *  ends it as a success: the reachability probe stops, and the screens read
 *  during the outage never get the refresh it would have brought. */
export async function fetchServerFirst<T, TKey extends QueryKey>(
    options: QueryExecuteOptions<T, Error, T, T, TKey>,
): Promise<T> {
    const { queryKey, queryFn } = options;
    if (typeof queryFn !== 'function') throw new Error('No query function');
    let data: T;
    try {
        data = await queryFn({
            client: queryClient,
            queryKey,
            signal: new AbortController().signal,
            meta: options.meta,
        });
    } catch (error) {
        if (error instanceof ApiError) throw error;
        const copy =
            queryClient.getQueryData<T>(queryKey) ??
            (await persister.retrieveQuery<T>(hashKey(queryKey)));
        if (copy === undefined) throw error;
        return copy;
    }
    queryClient.setQueryData<T>(queryKey, data);
    void persister.persistQueryByKey(queryKey, queryClient);
    return data;
}

/**
 * Start loading a detail from a load function, without waiting for it.
 *
 * The page opens at once and reads the same key with createQuery: it shows the
 * cached copy, or a skeleton until the answer lands (TanStack: "start
 * rendering the route as soon as possible"). A stale copy is refreshed in the
 * background. A copy a write invalidated is dropped first: it is known to be
 * wrong, and the page must show the write (back from the edit page) and the
 * neighbours it moved (see invalidateSection). Not a copy on screen, which
 * stays until its refresh lands: the network coming back invalidates the
 * entries on screen and reruns the loads. A layout that only reads the entry
 * (cachedDetail) does not keep it: it never loads it. Offline, the page shows
 * any copy, in memory or saved on the device: an invalidated one is kept, for
 * the server cannot replace it. Writes are blocked offline, so it is wrong
 * only after a write made just before the network went.
 *
 * `wait` holds the load until the page has its data, when it has no copy:
 * going back, the scroll position is restored on the page, not on a short
 * skeleton.
 */
export async function startDetail(
    queryKey: QueryKey,
    path: string,
    { wait = false }: { wait?: boolean } = {},
): Promise<void> {
    const query = queryClient.getQueryCache().find({ queryKey, exact: true });
    const shown = query?.observers.some(
        (observer) => observer.options.queryFn !== skipToken,
    );
    if (
        query?.state.isInvalidated &&
        !shown &&
        query.state.fetchStatus === 'idle' &&
        !get(offline)
    ) {
        void queryClient.resetQueries({ queryKey, exact: true });
        // Nor the copy saved on the device, which predates the write too.
        void forgetPersisted(query.queryHash);
    }
    // The page shows the failure, from its own query: nothing to do here.
    const loaded = loadDetail(queryKey, path);
    if (wait) await loaded;
}

/** Whether a detail is there to show: at once for a copy in the cache, which
 *  is refreshed in the background once stale, or once the server answers. A
 *  swipe preview shows only then. Shares the request startDetail started. */
export function loadDetail(queryKey: QueryKey, path: string): Promise<boolean> {
    const state = queryClient.getQueryState(queryKey);
    const loaded = queryClient
        .query({ queryKey, queryFn: () => apiQuery(path) })
        .then(
            () => true,
            () => false,
        );
    // Offline, an invalidated copy is kept (startDetail): no need to wait for
    // a request that cannot answer.
    if (state?.data !== undefined && (!state.isInvalidated || get(offline))) {
        return Promise.resolve(true);
    }
    return loaded;
}

/**
 * Wait for what a screen does after a write that succeeded: navigate, reload.
 * TanStack hands a rejection from `onSuccess` to `onError`, which would report
 * a write the server took as failed and invite the user to send it again. So
 * a failure here is ignored. The write stays pending until it is done.
 */
export async function followUp(task: Promise<unknown>): Promise<void> {
    await task.catch(() => {});
}

/** Drop both cached families of a section after a mutation.
 *
 * The detail half matters as much as the list: a detail payload embeds its
 * prev/next neighbour ids, so creating or deleting an item changes the *other*
 * items' details too — and a load served from a stale entry would navigate to
 * the wrong neighbour. Pass the two key prefixes, e.g. ('pieces', 'piece'). */
export function invalidateSection(
    listKey: QueryFamily,
    detailKey: QueryFamily,
): void {
    queryClient.invalidateQueries({ queryKey: family(listKey) });
    queryClient.invalidateQueries({ queryKey: family(detailKey) });
}

// Query-key factory. Invalidation works by prefix: invalidateQueries({queryKey:
// family('events')}) covers every filter/scope variant. `scope` is the effective band
// slug for detail keys, or 'all' for the aggregated list endpoints.
export const qk = {
    config: () => ['config'] as const,
    badges: () => ['badges'] as const,
    // The page a short link leads to.
    shareLink: (kind: string, code: string) =>
        ['shareLink', kind, code] as const,
    fanfare: (slug: string) => ['fanfare', slug] as const,
    musicians: (slug: string) => ['musicians', slug] as const,
    instruments: (slug: string) => ['instruments', slug] as const,
    expenseCategories: (slug: string) => ['expenseCategories', slug] as const,
    // The getting started card of a new band, for its board.
    gettingStarted: (slug: string) => ['gettingStarted', slug] as const,
    // The band a pending invitee is asked to join, with its instruments.
    invitation: (slug: string) => ['invitation', slug] as const,
    events: (scope: string, filters?: unknown) =>
        ['events', scope, filters ?? null] as const,
    event: (scope: string, id: string) => ['event', scope, id] as const,
    // The groups of events of a band, and one of them with its events. Apart
    // from 'events': the answers patch the event lists by that prefix.
    eventGroups: (slug: string) => ['eventGroups', slug] as const,
    eventGroup: (slug: string, id: string) => ['eventGroup', slug, id] as const,
    // The events a group's edit page offers to add to it.
    eventGroupCandidates: (slug: string, id: string) =>
        ['eventGroupCandidates', slug, id] as const,
    // What a "#" in a text offers to cite: pieces that match, and events.
    citePieces: (slug: string, term: string) =>
        ['cite', slug, 'pieces', term] as const,
    citeEvents: (slug: string) => ['cite', slug, 'events'] as const,
    // The attendance table. Not under 'events': a tap in a cell refreshes the
    // event lists, and must not reload the table it is changing.
    matrix: (slug: string, filters: unknown) =>
        ['matrix', slug, filters] as const,
    announcements: (scope: string, filters?: unknown) =>
        filters === undefined
            ? (['announcements', scope] as const)
            : (['announcements', scope, filters] as const),
    announcement: (scope: string, id: string) =>
        ['announcement', scope, id] as const,
    expenses: (scope: string, filters?: unknown) =>
        ['expenses', scope, filters ?? null] as const,
    // variant carries the filter suffix: the prev/next neighbours embedded in the
    // detail depend on it, so distinct filters must be distinct cache entries.
    expense: (scope: string, id: string, variant = '') =>
        ['expense', scope, id, variant] as const,
    pieces: (scope: string, search: string, filter: PieceFilter) =>
        ['pieces', scope, search, filter] as const,
    // Every piece of a band, in one list. It stays under 'pieces' so that what
    // drops the piece lists drops it too. The object in third place keeps it
    // apart from a search of the paged list, which has a string there. Its data
    // is an array, not the pages of the paged list: a `setQueriesData` on
    // ['pieces'] meets both.
    pieceIndex: (slug: string, filter: PieceFilter) =>
        ['pieces', slug, { every: true }, filter] as const,
    // Whether a band, or every band, has any piece that a filter keeps, and
    // the first one. Under 'pieces' too. The object in third place keeps it
    // apart from the paged list and the index.
    piecesProbe: (scope: string, filter: PieceFilter) =>
        ['pieces', scope, { probe: true }, filter] as const,
    // variant carries the setlist/position context that changes the neighbours.
    piece: (scope: string, id: string, variant = '') =>
        ['piece', scope, id, variant] as const,
    setlists: (scope: string) => ['setlists', scope] as const,
    setlist: (scope: string, id: string) => ['setlist', scope, id] as const,
    activity: (scope: string) => ['activity', scope] as const,
    notificationPreferences: (slug: string) =>
        ['notification-preferences', slug] as const,
    // A band's subscription, and what one would cost it.
    billing: (slug: string) => ['billing', slug] as const,
    quote: (slug: string, rhythm: string) =>
        ['billing', slug, 'quote', rhythm] as const,
    // The band's last export, which its board downloads.
    bandExport: (slug: string) => ['band-export', slug] as const,
    // The prices on the pricing page, the same for every band.
    prices: () => ['prices'] as const,
};

/** The first part of a key that qk makes. */
export type QueryFamily = ReturnType<(typeof qk)[keyof typeof qk]>[0];

/** The key that matches every query of a family, whatever its band or
 *  filters. */
export function family(name: QueryFamily): readonly [QueryFamily] {
    return [name];
}
