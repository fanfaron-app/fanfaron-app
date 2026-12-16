import { ALL_SCOPE, READ_PARAM } from '#lib/nav.ts';
import { qk, startDetail } from '#lib/query.ts';
import { navigating } from '$app/state';

/** Open the piece at once: the page reads it from the cache, or shows a
 *  skeleton until it lands. Going back, wait for it: see startDetail. The
 *  reader waits too: it opens over the piece, so it needs the piece first. */
export async function load({
    params,
    url,
    untrack,
}: {
    params: { slug: string; pieceId: string };
    url: URL;
    untrack: <T>(fn: () => T) => T;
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

    // Read untracked: opening or closing the reader must not run this again.
    const reading = untrack(() => url.searchParams.has(READ_PARAM));
    await startDetail(queryKey, path, {
        wait: reading || navigating.type === 'popstate',
    });
    return { queryKey, path, pieceId: params.pieceId };
}
