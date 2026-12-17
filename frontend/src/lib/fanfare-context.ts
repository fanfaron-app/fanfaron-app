import { error, redirect } from '@sveltejs/kit';
import type { PersistedQuery } from '@tanstack/query-persist-client-core';
import { hashKey, isCancelledError } from '@tanstack/svelte-query';
import { servedFromLegacy } from '#lib/offline/legacy.ts';
import { forgetPersisted, restoredFromDevice } from '#lib/offline/persister.ts';
import {
    ApiError,
    apiQuery,
    DeviceCopyError,
    fetchFresh,
    persister,
    qk,
    queryClient,
} from '#lib/query.ts';
import { invalidate } from '$app/navigation';

/** Statuses by which the server says the user has no access to the band. */
const NO_ACCESS = new Set([401, 403, 404]);

/** Dependency of the band layout load on the context of one band. */
export function fanfareContextDep(slug: string): `${string}:${string}` {
    return `app:fanfare-context-${slug}`;
}

/** The band, the signed-in musician's membership and the instruments. */
interface RawContext {
    // biome-ignore lint/suspicious/noExplicitAny: the layout data was untyped before the cache, and its pages still read it that way
    fanfare: any;
    // biome-ignore lint/suspicious/noExplicitAny: same as above
    musician: any;
    // biome-ignore lint/suspicious/noExplicitAny: same as above
    instruments: any;
    /** Instruments the band does not play but keeps sheet music for, such as
     *  the conductor. Missing from a backend older than them. */
    other_instruments: { id: string; kind: string }[];
}

/** The bands whose context in the cache is the copy saved on the device,
 *  which the server has not confirmed yet. */
const unconfirmed = new Set<string>();

/** Whether the context of a band in the cache is a copy kept on the device,
 *  which the server has not confirmed: saved by this version of the app, or
 *  kept by an older one (legacy.ts). */
function fromDevice(slug: string): boolean {
    return (
        unconfirmed.has(slug) ||
        restoredFromDevice(hashKey(qk.fanfare(slug))) ||
        servedFromLegacy(`/api/fanfare/${slug}`)
    );
}

/** Fetch the context of a band. Throws ApiError on a non-ok status. */
async function fetchContext(slug: string): Promise<RawContext> {
    const data = await apiQuery<RawContext>(`/api/fanfare/${slug}`);
    unconfirmed.delete(slug);
    return {
        fanfare: data.fanfare,
        musician: data.musician,
        instruments: data.instruments,
        other_instruments: data.other_instruments ?? [],
    };
}

export type FanfareContext = RawContext;

/** Query options for the context of a band. Kept for the whole session: it is
 *  small, and every page of the band reads it. A failed request is not
 *  retried: the load reports it at once, as it did before the cache. */
function contextQuery(slug: string) {
    return {
        queryKey: qk.fanfare(slug),
        queryFn: () => fetchContext(slug),
        staleTime: 0,
        gcTime: Number.POSITIVE_INFINITY,
        retry: false,
    };
}

/** Forget the context of a band, also the copy saved on the device. */
function forget(slug: string): void {
    unconfirmed.delete(slug);
    queryClient.removeQueries({ queryKey: qk.fanfare(slug), exact: true });
    void forgetPersisted(hashKey(qk.fanfare(slug)));
}

/** The context of a band saved on the device, put back in the cache with
 *  its age. Undefined when none is saved. */
async function restoreSaved(slug: string): Promise<FanfareContext | undefined> {
    const key = qk.fanfare(slug);
    // The persister hands the saved entry, with its age, to the callback a
    // moment after it returns the data.
    const entry = await new Promise<PersistedQuery | undefined>((resolve) => {
        void persister.retrieveQuery(hashKey(key), resolve).then((data) => {
            if (data === undefined) resolve(undefined);
        });
    });
    // Another load may have filled the cache meanwhile: its copy wins.
    const current = queryClient.getQueryData<FanfareContext>(key);
    if (current !== undefined || entry === undefined) return current;
    unconfirmed.add(slug);
    return queryClient.setQueryData<FanfareContext>(
        key,
        entry.state.data as FanfareContext,
        { updatedAt: entry.state.dataUpdatedAt },
    );
}

/** Check a cached context against the server without holding the navigation.
 *  The load reruns when the context changed, or when access was lost so that
 *  it can redirect. Any other failure keeps the cached copy. */
function revalidate(slug: string, cached: FanfareContext): void {
    queryClient.fetchQuery(contextQuery(slug)).then(
        () => {
            // The cache keeps the same object when nothing changed.
            if (queryClient.getQueryData(qk.fanfare(slug)) === cached) return;
            // `true` keeps `page.state`: without it, a sheet open at that
            // moment loses its history entry and closes (close-on-back.svelte.ts).
            void invalidate(fanfareContextDep(slug), true);
        },
        (err: unknown) => {
            if (!(err instanceof ApiError && NO_ACCESS.has(err.status))) {
                return;
            }
            forget(slug);
            void invalidate(fanfareContextDep(slug), true);
        },
    );
}

/**
 * The context of a band, for its layout load.
 *
 * Moving to another page of the band shows the cached context at once and
 * checks it in the background. A refresh waits for the server, because its
 * callers read the result right after. So does the first visit to a band, and
 * a visit after something invalidated the cached context.
 *
 * Throws ApiError when the server answers with an error. Any other error means
 * the server could not be reached and nothing is cached. `forForm` never
 * answers with the copy saved on the device: a form seeded from it would send
 * the old values back.
 */
export async function loadFanfareContext(
    slug: string,
    refresh: boolean,
    forForm = false,
): Promise<FanfareContext> {
    const key = qk.fanfare(slug);
    const cached = queryClient.getQueryData<FanfareContext>(key);
    const invalidated = queryClient.getQueryState(key)?.isInvalidated ?? false;
    if (cached && !refresh && !invalidated) {
        revalidate(slug, cached);
        return cached;
    }
    // A cold start: the copy saved on the device, checked the same way. The
    // layout reads it once: the check reruns it when the copy was out of date.
    if (!cached && !refresh) {
        const saved = await restoreSaved(slug);
        if (saved) {
            revalidate(slug, saved);
            return saved;
        }
    }
    try {
        // Never the copy saved on the device: a refresh is read right after,
        // and the first visit restored it above already.
        const context = await fetchFresh(contextQuery(slug));
        if (forForm && fromDevice(slug)) throw new DeviceCopyError();
        return context;
    } catch (err) {
        // A write that changed the context cancels the read in flight, whose
        // answer predates it. Ask again.
        if (isCancelledError(err)) {
            return loadFanfareContext(slug, true, forForm);
        }
        if (err instanceof ApiError) {
            forget(slug);
            throw err;
        }
        // Unreachable server: the copy in memory beats an error screen.
        if (cached && !(forForm && fromDevice(slug))) return cached;
        throw err;
    }
}

/** The context of a band, for a load. A server error sends the user home, as
 *  a band they cannot open does; an unreachable server shows the offline
 *  error. `forForm` as for loadFanfareContext. */
export async function loadBand(
    slug: string,
    refresh: boolean,
    forForm = false,
): Promise<FanfareContext> {
    try {
        return await loadFanfareContext(slug, refresh, forForm);
    } catch (err) {
        if (err instanceof ApiError) {
            throw redirect(302, '/fanfare/all/activity');
        }
        throw error(503, 'offline');
    }
}

/** Load in the background the contexts of bands not yet cached. In the view
 *  of all bands, an event of a band never opened in the session would
 *  otherwise wait for its band's context before the page changes. A failure
 *  is left to the load of that band, which asks again. */
export function prefetchFanfareContexts(slugs: readonly string[]): void {
    for (const slug of slugs) {
        if (queryClient.getQueryData(qk.fanfare(slug)) !== undefined) continue;
        void queryClient.query(contextQuery(slug)).catch(() => {});
    }
}

/** Reload the context of a band now, after a write that changed it, such as a
 *  part that added an instrument the band does not play. */
export async function refreshFanfareContext(slug: string): Promise<void> {
    await queryClient.invalidateQueries({
        queryKey: qk.fanfare(slug),
        refetchType: 'none',
    });
    await invalidate(fanfareContextDep(slug), true);
}
