import { queryOptions } from '@tanstack/svelte-query';
import { activeParam, type PieceFilter } from '#lib/list-sources.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { apiQuery, qk } from '#lib/query.ts';

// Whether a section of a band has any item at all, which decides between the
// list and the empty state. One row is enough. Each probe has a key of its own:
// the paginated lists cache another payload shape.

/** Whether the band has any event, past or upcoming. */
export function eventsProbeOptions(slug: string) {
    return queryOptions({
        queryKey: qk.events(slug, { probe: true }),
        queryFn: () =>
            apiQuery<{ items: unknown[] }>(
                `/api/fanfare/${slug}/events?filter=all&limit=1`,
            ),
    });
}

/** Whether the band has any announcement. */
export function announcementsProbeOptions(slug: string) {
    return queryOptions({
        queryKey: qk.announcements(slug, { probe: true }),
        queryFn: () =>
            apiQuery<{ items: unknown[] }>(
                `/api/fanfare/${slug}/announcements?limit=1`,
            ),
    });
}

/** Whether the band has any claim. */
export function expensesProbeOptions(slug: string) {
    return queryOptions({
        queryKey: qk.expenses(slug, { probe: true }),
        queryFn: () =>
            apiQuery<{ items: unknown[] }>(
                `/api/fanfare/${slug}/expenses?limit=1`,
            ),
    });
}

/** The first piece of the band, or of every band, that a filter keeps: one
 *  row says whether there is any. */
export function piecesProbeOptions(scope: string, filter: PieceFilter) {
    const base =
        scope === ALL_SCOPE
            ? '/api/auth/pieces'
            : `/api/fanfare/${scope}/pieces`;
    const active = activeParam(filter);
    return queryOptions({
        queryKey: qk.piecesProbe(scope, filter),
        queryFn: () =>
            apiQuery<{ items: { id: string }[] }>(
                `${base}?limit=1${active ? `&active=${active}` : ''}`,
            ),
    });
}
