import { queryOptions } from '@tanstack/svelte-query';
import { IMMINENT_FILTER, type ImminentEvent } from '#lib/imminent.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { apiQuery, qk } from '#lib/query.ts';

type BandFields = 'fanfare_name' | 'fanfare_slug' | 'fanfare_logo';

/** An imminent event as the API lists it. A band's list does not say which
 *  band its events belong to: the page adds it. */
export type ImminentItem = Omit<ImminentEvent, BandFields> &
    Partial<Pick<ImminentEvent, BandFields>>;

/** The imminent events of a band, or of every band. */
export function imminentOptions(scope: string) {
    const path =
        scope === ALL_SCOPE
            ? '/api/auth/events?filter=imminent&limit=20'
            : `/api/fanfare/${scope}/events?filter=imminent&limit=20`;
    return queryOptions({
        queryKey: qk.events(scope, IMMINENT_FILTER),
        queryFn: async () =>
            (await apiQuery<{ items: ImminentItem[] }>(path)).items,
    });
}
