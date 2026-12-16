import { queryOptions } from '@tanstack/svelte-query';
import { ALL_SCOPE } from '#lib/nav.ts';
import { apiQuery, qk } from '#lib/query.ts';

/** A setlist as the list returns it. Only the rows of the aggregated list
 *  include their band. */
export interface SetlistSummary {
    id: string;
    name: string;
    /** The code of its short link. Absent from a copy cached before the API
     *  sent it. */
    share_code?: string;
    is_active: boolean;
    tune_count: number;
    /** The durations of its tunes added up, and how many tunes have none.
     *  Absent from a copy cached before the API sent them. */
    duration_seconds?: number;
    untimed_count?: number;
    event_count: number;
    created_at: string;
    updated_at: string;
    fanfare_name?: string;
    fanfare_slug?: string;
}

/** The setlists of one band, or of every band (ALL_SCOPE). */
export function setlistsOptions(scope: string) {
    return queryOptions({
        queryKey: qk.setlists(scope),
        queryFn: () =>
            apiQuery<SetlistSummary[]>(
                scope === ALL_SCOPE
                    ? '/api/auth/setlists'
                    : `/api/fanfare/${scope}/setlists`,
            ),
    });
}

/** A tune of a setlist, at its place in the setlist. */
export interface SetlistItem {
    id: string;
    piece_id: string;
    title: string;
    composer: string | null;
    /** How long the tune lasts, in seconds. Absent from a copy cached before
     *  the API sent it. */
    duration_seconds?: number | null;
    position: number;
}

/** The parts of a setlist's detail that its pages need. */
export interface SetlistTunes {
    id: string;
    name: string;
    /** The code of its short link. Absent from a copy cached before the API
     *  sent it. */
    share_code?: string;
    items: SetlistItem[];
}

/** One setlist of a band, with its tunes. The setlist pages share the entry. */
export function setlistOptions(slug: string, id: string) {
    return queryOptions({
        queryKey: qk.setlist(slug, id),
        queryFn: () =>
            apiQuery<SetlistTunes>(`/api/fanfare/${slug}/setlists/${id}`),
    });
}
