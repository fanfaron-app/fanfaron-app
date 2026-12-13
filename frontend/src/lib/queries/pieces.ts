import { queryOptions } from '@tanstack/svelte-query';
import { activeParam, type PieceFilter } from '#lib/list-sources.ts';
import { apiQuery, qk } from '#lib/query.ts';

/** A piece as the list returns it. */
export interface PieceIndexItem {
    id: string;
    title: string;
    composer: string | null;
    is_active: boolean;
}

/** One page of the piece list. */
interface PiecePage {
    items: PieceIndexItem[];
    next_cursor: string | null;
}

/** The largest page the API serves. */
const PAGE_SIZE = 100;

/** Every piece of a band that a filter keeps, in title order.
 *  The pages are fetched one after the other, and each one is kept for
 *  offline use, like any read. The offline library fetches the same pages. */
export async function fetchPieceIndex(
    slug: string,
    filter: PieceFilter,
): Promise<PieceIndexItem[]> {
    const pieces: PieceIndexItem[] = [];
    const seen = new Set<string>();
    let cursor: string | null = null;
    do {
        const params = new URLSearchParams({ limit: String(PAGE_SIZE) });
        const active = activeParam(filter);
        if (active) params.set('active', active);
        if (cursor) {
            params.set('cursor', cursor);
            seen.add(cursor);
        }
        const page: PiecePage = await apiQuery<PiecePage>(
            `/api/fanfare/${slug}/pieces?${params}`,
        );
        pieces.push(...page.items);
        cursor = page.next_cursor;
        // A cursor met before would loop forever: a stale cached page can
        // hand one back.
    } while (cursor && !seen.has(cursor));
    return pieces;
}

/** The query of every piece of a band. See `fetchPieceIndex`. */
export function pieceIndexOptions(slug: string, filter: PieceFilter) {
    return queryOptions({
        queryKey: qk.pieceIndex(slug, filter),
        queryFn: () => fetchPieceIndex(slug, filter),
    });
}
