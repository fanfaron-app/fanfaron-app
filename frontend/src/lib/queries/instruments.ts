import { queryOptions } from '@tanstack/svelte-query';
import { apiQuery, qk } from '#lib/query.ts';

/** An instrument of the band, as the instruments list returns it. */
export interface InstrumentItem {
    id: string;
    kind: string;
    /** Null when the band keeps no desk for it. */
    minimum_required: number | null;
    musician_count: number;
}

/** The instruments of a band, in their order. */
export function instrumentsOptions(slug: string) {
    return queryOptions({
        queryKey: qk.instruments(slug),
        queryFn: () =>
            apiQuery<InstrumentItem[]>(`/api/fanfare/${slug}/instruments`),
    });
}
