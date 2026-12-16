import { error, redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import {
    fanfareContextDep,
    loadFanfareContext,
    prefetchFanfareContexts,
} from '#lib/fanfare-context.ts';
import { featureAvailable } from '#lib/features.ts';
import { ALL_SCOPE, SECTIONS } from '#lib/nav.ts';
import { ApiError } from '#lib/query.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import { page } from '$app/state';

/** The toggleable section a URL targets (setlists live under partitions). */
function sectionFromPath(url: URL): string | null {
    const parts = url.pathname.split('/');
    if (parts[3] === 'partitions' && parts[4] === 'setlists') return 'setlists';
    return parts[3] ?? null;
}

/** The context of a band. A server error sends the user home, as a band they
 *  cannot open does; an unreachable server shows the offline error. */
async function loadFanfare(slug: string, refresh: boolean) {
    try {
        return await loadFanfareContext(slug, refresh);
    } catch (err) {
        if (err instanceof ApiError) {
            throw redirect(302, '/fanfare/all/activity');
        }
        throw error(503, 'offline');
    }
}

/** The band shown by the page, or none in the aggregated scope without a
 *  detail pane. Also sends direct hits on a section the band turned off home. */
export async function load({
    params,
    url,
    depends,
    untrack,
    parent,
}: {
    params: { slug: string };
    url: URL;
    depends: (...deps: `${string}:${string}`[]) => void;
    untrack: <T>(fn: () => T) => T;
    parent: () => Promise<unknown>;
}) {
    // A rerun on the page already shown is a refresh: refreshAll, or the
    // network coming back. A navigation or a preload targets another URL.
    // Read untracked, or a filter that only changes the query would rerun this.
    const refresh = untrack(() => url.href) === page.url.href;
    // Aggregated "all" scope. With ?f=<slug> (detail pane), load that band's
    // context so the detail renders; without it, stay in multi context. Keep the
    // same keys (values undefined) so page data stays permissively typed.
    if (params.slug === ALL_SCOPE) {
        // Per-band-only sections (settings, musicians, instruments) have no
        // aggregated view; a direct hit lands on the aggregated home instead of
        // rendering a band-less, stale page.
        const section = url.pathname.split('/')[3];
        // The settings of every band are reached from the one settings menu.
        if (section === 'settings') throw redirect(302, '/settings');
        if (section && !(SECTIONS as readonly string[]).includes(section)) {
            throw redirect(302, '/fanfare/all/activity');
        }
        // A row of the aggregated lists opens a page of its band: its
        // context is ready by then. Not a band the user has yet to join.
        // After the parent load, which fetches the bands on a start, but
        // without holding this one.
        // Nothing to load when the parent redirects, to the sign-in.
        void parent().then(
            () =>
                prefetchFanfareContexts(
                    get(userFanfares)
                        .filter((band) => !band.is_pending)
                        .map((band) => band.slug),
                ),
            () => {},
        );
        const f = url.searchParams.get('f');
        if (!f) {
            return {
                fanfare: undefined,
                musician: undefined,
                instruments: [],
                other_instruments: [],
            };
        }
        depends(fanfareContextDep(f));
        return loadFanfare(f, refresh);
    }

    depends(fanfareContextDep(params.slug));
    let result = await loadFanfare(params.slug, refresh);
    // A section disabled for this band has no page; send direct hits home.
    // The cached context may predate the section being turned on, so ask the
    // server before sending anyone away.
    const section = sectionFromPath(url);
    if (section && !featureAvailable(result.fanfare, section) && !refresh) {
        result = await loadFanfare(params.slug, true);
    }
    if (section && !featureAvailable(result.fanfare, section)) {
        throw redirect(302, `/fanfare/${params.slug}/activity`);
    }
    return result;
}
