/**
 * The neighbours of the piece shown, as the partitions layout finds them in
 * the list beside it. The piece page reads them for its full-screen reader,
 * so the reader and the swipe go to the same pieces.
 */

import { getContext, setContext } from 'svelte';

/** Where the swipe goes from the piece shown. */
export interface PieceNeighbors {
    readonly previousHref: string | null;
    readonly nextHref: string | null;
}

const KEY = Symbol('piece-neighbors');

/** Hand the neighbours down to the piece page. Call it while the layout
 *  initialises, with getters that stay current. */
export function providePieceNeighbors(neighbors: PieceNeighbors): void {
    setContext(KEY, neighbors);
}

/** The neighbours the layout found, if the page sits in the partitions
 *  layout. A piece opened from the activity feed has none. */
export function pieceNeighbors(): PieceNeighbors | undefined {
    return getContext<PieceNeighbors | undefined>(KEY);
}
