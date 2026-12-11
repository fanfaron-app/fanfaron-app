import { queryOptions } from '@tanstack/svelte-query';
import { apiQuery, qk } from '#lib/query.ts';

export interface InstrumentInfo {
    id: string;
    kind: string;
}

export interface MusicianItem {
    id: string;
    user_name: string;
    email: string | null;
    phone: string | null;
    avatar: string | null;
    // Null both where nothing was entered and where this reader may not see
    // it — the board, and the member themselves, are the only ones served.
    garment_cut: string | null;
    garment_size: string | null;
    diet: string | null;
    primary_instrument: InstrumentInfo | null;
    role: string;
    is_board: boolean;
    is_pending: boolean;
    has_left: boolean;
    created_at: string;
}

/** The roster of a band. */
export function musiciansOptions(slug: string) {
    return queryOptions({
        queryKey: qk.musicians(slug),
        queryFn: () =>
            apiQuery<MusicianItem[]>(`/api/fanfare/${slug}/musicians`),
    });
}
