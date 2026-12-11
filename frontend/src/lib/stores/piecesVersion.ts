import { writable } from 'svelte/store';

/**
 * Bumped whenever a piece is created, edited or deleted. List refreshing is now
 * handled by invalidating the ['pieces'] queries; this store survives as the
 * signal that the *offline* keep-all library must reconcile (see the partitions
 * layout, which re-runs reconcile() on every bump).
 */
export const piecesVersion = writable(0);

export function bumpPieces(): void {
    piecesVersion.update((n) => n + 1);
}
