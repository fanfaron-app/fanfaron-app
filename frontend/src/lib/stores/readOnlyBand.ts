import { writable } from 'svelte/store';
import type { Fanfare } from '#lib/stores/auth.ts';

/**
 * The name of the band the page shows, while that band is read-only. Null on
 * any other page, and in the all-bands views, which show no single band.
 *
 * The band layout sets it. The write guard reads it to block what would
 * change the band, as it does offline.
 */
export const readOnlyBand = writable<string | null>(null);

/** Whether nobody may change the band. A band cached by an older build, with
 *  no cover yet, counts as covered. */
export function isReadOnly(fanfare: Fanfare | undefined): boolean {
    return fanfare?.cover?.state === 'read_only';
}
