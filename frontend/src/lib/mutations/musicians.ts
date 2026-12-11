import { mutationOptions } from '@tanstack/svelte-query';
import { writeJson } from '#lib/mutations/write.ts';
import type { MusicianItem } from '#lib/queries/musicians.ts';

/** What a change to a membership may carry. */
export interface MusicianUpdate {
    role?: string;
    primary_instrument_id?: string | null;
    share_email?: boolean;
    share_phone?: boolean;
}

/**
 * Change a membership of the band: `me` for the signed-in musician's own.
 * Each screen declares what the change invalidates: the roster, the band
 * context for one's own row, the instruments for an instrument.
 */
export function updateMusicianOptions(slug: string, musician: string) {
    return mutationOptions({
        mutationFn: (update: MusicianUpdate) =>
            writeJson<MusicianItem>(
                'PATCH',
                `/api/fanfare/${slug}/musicians/${musician}`,
                update,
            ),
    });
}
