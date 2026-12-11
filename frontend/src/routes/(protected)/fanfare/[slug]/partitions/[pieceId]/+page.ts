import { error, redirect } from '@sveltejs/kit';
import { ALL_SCOPE } from '#lib/nav.ts';
import { ApiError, ensureDetail, qk } from '#lib/query.ts';

export async function load({
    params,
    url,
}: {
    params: { slug: string; pieceId: string };
    url: URL;
}) {
    // In "all" scope the real band comes from ?f; otherwise it's the slug.
    const scopeSlug =
        params.slug === ALL_SCOPE ? url.searchParams.get('f') : params.slug;

    // A setlist context (?setlist=&pos=) makes the neighbors follow the setlist
    // order instead of the alphabetical library.
    const setlistParam = url.searchParams.get('setlist');
    const pos = url.searchParams.get('pos');
    let variant = '';
    if (setlistParam && pos !== null) {
        variant = `?setlist=${encodeURIComponent(setlistParam)}&pos=${encodeURIComponent(pos)}`;
    }
    const path = `/api/fanfare/${scopeSlug}/pieces/${params.pieceId}${variant}`;

    const queryKey = qk.piece(scopeSlug ?? '', params.pieceId, variant);
    // A piece opened before shows at once, from the cache, and the page shows
    // the refreshed copy when it lands. Only one never opened waits.
    const piece = await ensureDetail(queryKey, path).catch((e: unknown) => {
        if (e instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/partitions`);
        }
        throw error(503, 'offline');
    });

    return {
        queryKey,
        path,
        piece,
        previousId: piece.previous_id as string | null,
        nextId: piece.next_id as string | null,
        setlist: (piece.setlist ?? null) as {
            id: string;
            name: string;
            position: number;
            size: number;
        } | null,
    };
}
