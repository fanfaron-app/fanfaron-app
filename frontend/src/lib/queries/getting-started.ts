import { queryOptions } from '@tanstack/svelte-query';
import { ALL_SCOPE } from '#lib/nav.ts';
import { apiQuery, qk } from '#lib/query.ts';

/** A step of the getting started card. */
export interface GettingStartedStep {
    key: 'invite' | 'event' | 'sheet_music' | 'announcement';
    done: boolean;
}

/** The getting started card of a new band. */
export interface GettingStarted {
    /** In the order shown. A step whose feature is off is left out. */
    steps: GettingStartedStep[];
    /** How many musicians the board invited, joined or not. */
    invited: number;
    /** Whether this board member closed the card in the feed. The navigation
     *  still leads to it. */
    closed: boolean;
}

/** A band the account may see the card of. */
interface CandidateBand {
    slug: string;
    is_board?: boolean;
    is_pending?: boolean;
    getting_started_until?: string | null;
}

/** The bands whose card is worth asking for: the scoped band alone, or in the
 *  aggregated scope every band, where the account sits on the board and the
 *  server still shows the card. */
export function gettingStartedCandidates<T extends CandidateBand>(
    fanfares: T[],
    scope: string,
    now = Date.now(),
): T[] {
    return fanfares.filter(
        (f) =>
            (scope === ALL_SCOPE || f.slug === scope) &&
            f.is_board &&
            !f.is_pending &&
            !!f.getting_started_until &&
            Date.parse(f.getting_started_until) > now,
    );
}

/** The card of a band, for its board. Null when there is none: an older
 *  band, or every step done. */
export function gettingStartedOptions(slug: string) {
    return queryOptions({
        queryKey: qk.gettingStarted(slug),
        queryFn: () =>
            apiQuery<GettingStarted | null>(
                `/api/fanfare/${slug}/getting-started`,
            ),
        // A step done on another page ticks on the way back.
        staleTime: 0,
    });
}
