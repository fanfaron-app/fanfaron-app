import {
    noop,
    type QueryExecuteOptions,
    type QueryKey,
} from '@tanstack/svelte-query';
import { get } from 'svelte/store';
import { appStarted } from '#lib/app-started.ts';
import {
    filterScope,
    seesHidden,
    startingFilters,
} from '#lib/event-filters.ts';
import { featureAvailable } from '#lib/features.ts';
import { prefetchInfinite, prefetchList } from '#lib/list-query.ts';
import {
    activityListSource,
    announcementListSource,
    eventListSource,
    expenseDirectorySource,
    expenseListFilters,
    expenseListSource,
    type ListSource,
    pieceListSource,
} from '#lib/list-sources.ts';
import { ALL_SCOPE, defaultScope, inAggregate } from '#lib/nav.ts';
import { loadProfile } from '#lib/offline/profile.ts';
import { imminentOptions } from '#lib/queries/imminent.ts';
import { matrixOptions, matrixShownFilters } from '#lib/queries/matrix.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { setlistsOptions } from '#lib/queries/setlists.ts';
import { family, queryClient } from '#lib/query.ts';
import { auth, type Fanfare } from '#lib/stores/auth.ts';

// Each tab starts loading its list from its load function, which runs beside
// the session check on a cold start, and at the start of the navigation on a
// tab switch: the rows can come with the page, instead of one round trip
// after it. The rule is the same everywhere:
// - the query is the one the page reads, defined once;
// - a list loaded page by page and already in the cache is left to the page,
//   which refreshes it as it needs; another query is refreshed when stale;
// - the first page the app shows waits a little for its lists, so the header
//   and the rows come in the same frame: see `firstPageReady`;
// - a section the band turned off, or a band the user has not joined yet, is
//   not asked for: it would refuse. A user the device does not know yet is
//   asked for anyway: a refusal is not asked again.

interface KnownUser {
    id: string;
    fanfares: Fanfare[];
}

/** Who uses the app, without waiting for the network: the session once
 *  checked, else the profile kept on the device. */
async function knownUser(): Promise<KnownUser | null> {
    const state = get(auth);
    if (state.checked) {
        return state.user
            ? { id: state.user.id, fanfares: state.fanfares }
            : null;
    }
    const profile = await loadProfile();
    if (!profile?.user) return null;
    return { id: profile.user.id, fanfares: profile.fanfares ?? [] };
}

/** The band of a scope, among the user's: none in the aggregated scope. */
function bandOf(scope: string, user: KnownUser | null): Fanfare | null {
    return user?.fanfares.find((f) => f.slug === scope) ?? null;
}

/** Whether a section of a scope loads. Every band's section shows in the
 *  aggregated scope. */
function sectionOn(
    scope: string,
    section: string,
    user: KnownUser | null,
): boolean {
    if (scope === ALL_SCOPE || !user) return true;
    const band = bandOf(scope, user);
    return !!band && !band.is_pending && featureAvailable(band, section);
}

/** Start a query the page reads in full. A fresh copy is not asked again. */
function prefetchQuery<TData, TKey extends QueryKey>(
    options: QueryExecuteOptions<TData, Error, TData, TData, TKey>,
): Promise<void> {
    return queryClient.query(options).then(noop, noop);
}

/** Start a list the page loads page by page. */
function prefetchSource<T>(source: ListSource<T>): Promise<void> {
    return prefetchList(source.queryKey, source.queryFn);
}

/** The filters the agenda and the table open with: the link's, else the ones
 *  the user kept for the band, else the defaults. `board` tells whether the
 *  page may show the drafts and the deleted events. */
function openingFilters(
    scope: string,
    params: URLSearchParams,
    user: KnownUser | null,
    board: boolean,
) {
    return startingFilters(params, filterScope(user?.id ?? '', scope), board);
}

/** How long after the session check the first page waits for its lists. */
const FIRST_PAGE_GRACE_MS = 100;

/** The end of that moment, once the first page started waiting. */
let firstPageGrace: Promise<void> | null = null;

/** Resolve once the session is checked. */
function sessionChecked(): Promise<void> {
    return new Promise((resolve) => {
        const stop = auth.subscribe((state) => {
            if (!state.checked) return;
            resolve();
            queueMicrotask(() => stop());
        });
    });
}

/** For the first page the app shows, wait for its lists before showing it,
 *  but no longer than a moment after the session check: without it, the
 *  header shows first and the rows a few frames later. A slow list shows its
 *  skeleton as before. Any later page shows at once, its transition
 *  starting without delay. */
export async function firstPageReady(loading: Promise<void>): Promise<void> {
    if (appStarted()) return;
    // One moment for the whole first navigation: a redirect inside it, as
    // from the expenses root to a directory, does not wait again.
    firstPageGrace ??= sessionChecked().then(
        () =>
            new Promise<void>((resolve) =>
                setTimeout(resolve, FIRST_PAGE_GRACE_MS),
            ),
    );
    // A list that fails shows its own failure: the page itself still opens.
    await Promise.race([loading.catch(() => {}), firstPageGrace]);
}

/** The feed of a scope and its imminent events. */
export async function prefetchActivity(scope: string): Promise<void> {
    const feed = prefetchSource(activityListSource(scope));
    // The band of imminent events sits above the feed: it must come with it.
    const imminent = sectionOn(scope, 'events', await knownUser())
        ? prefetchQuery(imminentOptions(scope))
        : null;
    await Promise.all([feed, imminent]);
}

/** Both sides of the agenda. An agenda already opened in this session keeps
 *  the lists it has, which may reach an event far from today: it is left
 *  alone. */
export async function prefetchAgenda(
    scope: string,
    params: URLSearchParams,
): Promise<void> {
    const opened = queryClient
        .getQueryCache()
        .findAll({ queryKey: [...family('events'), scope] })
        .some((query) => {
            const filters = query.queryKey[2] as { filter?: string } | null;
            return (
                filters?.filter === 'ended' || filters?.filter === 'upcoming'
            );
        });
    if (opened) return;
    const user = await knownUser();
    if (!sectionOn(scope, 'events', user)) return;
    const { statuses, typeIds } = openingFilters(
        scope,
        params,
        user,
        seesHidden(scope, user?.fanfares ?? []),
    );
    await Promise.all(
        (['ended', 'upcoming'] as const).map((filter) =>
            prefetchSource(
                eventListSource(scope, { filter, statuses, typeIds }),
            ),
        ),
    );
}

/** Both sides of a band's attendance table. */
export async function prefetchMatrix(
    slug: string,
    params: URLSearchParams,
): Promise<void> {
    const user = await knownUser();
    if (!sectionOn(slug, 'events', user) || slug === ALL_SCOPE) return;
    const { statuses, typeIds } = openingFilters(slug, params, user, false);
    const shown = matrixShownFilters(statuses, typeIds);
    await Promise.all(
        (['ended', 'upcoming'] as const).map((side) =>
            prefetchInfinite(matrixOptions(slug, { side, ...shown })),
        ),
    );
}

/** The announcements of a scope. */
export async function prefetchAnnouncements(scope: string): Promise<void> {
    if (!sectionOn(scope, 'announcements', await knownUser())) return;
    await prefetchSource(announcementListSource(scope));
}

/** The pieces of a scope, or its setlists. The piece list starts with no
 *  search and without the archives each time it is shown. */
export async function prefetchPartitions(
    scope: string,
    pathname: string,
): Promise<void> {
    const user = await knownUser();
    if (pathname.split('/')[4] === 'setlists') {
        if (sectionOn(scope, 'setlists', user)) {
            await prefetchQuery(setlistsOptions(scope));
        }
        return;
    }
    if (!sectionOn(scope, 'partitions', user)) return;
    await prefetchSource(pieceListSource(scope, '', 'active'));
}

/** The claims of a scope: the directory the board reads, or a member's own
 *  claims, with the list's filters. */
export async function prefetchExpenses(scope: string, url: URL): Promise<void> {
    const user = await knownUser();
    if (!sectionOn(scope, 'expenses', user)) return;
    const board =
        scope === ALL_SCOPE
            ? !!user?.fanfares.some((f) => inAggregate(f) && f.is_board)
            : !!bandOf(scope, user)?.is_board;
    if (!board) {
        await prefetchSource(expenseListSource(scope, expenseListFilters(url)));
        return;
    }
    // The rule of the expenses master: the tab in the path, else the one a
    // claim or the new claim form came from.
    const tab = url.pathname.split('/')[4];
    const byEvent =
        tab === 'by-event' ||
        (tab !== 'by-musician' && url.searchParams.get('view') === 'event');
    await prefetchSource(
        expenseDirectorySource(scope, byEvent ? 'by-event' : 'by-musician'),
    );
}

/** The members of a band. */
export async function prefetchMembers(slug: string): Promise<void> {
    if (slug === ALL_SCOPE) return;
    await prefetchQuery(musiciansOptions(slug));
}

/** The home page of the user the device remembers: the app opens on it once
 *  the session is checked. Nothing when no one is remembered. A home that
 *  changed since only costs a request. */
export async function prefetchHome(): Promise<void> {
    const user = await knownUser();
    if (!user) return;
    // The rule of `homeHref`, on the bands remembered.
    await prefetchActivity(
        defaultScope(user.fanfares.filter((f) => !f.is_pending)),
    );
}
