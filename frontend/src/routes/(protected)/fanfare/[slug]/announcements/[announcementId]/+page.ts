import { ALL_SCOPE } from '#lib/nav.ts';
import { announcementNeighborOptions } from '#lib/queries/announcements.ts';
import { fetchServerFirst, qk, startDetail } from '#lib/query.ts';
import { navigating } from '$app/state';

/** The announcement next to this one, or null when it cannot be known. */
function fetchNeighbor(
    slug: string,
    announcementId: string,
    direction: 'newer' | 'older',
) {
    return fetchServerFirst(
        announcementNeighborOptions(slug, announcementId, direction),
    ).catch(() => null);
}

/** Open the announcement at once: the page reads it from the cache, or shows
 *  what the list knew until it lands. Going back, wait for it: see
 *  startDetail. */
export async function load({
    params,
    url,
}: {
    params: { slug: string; announcementId: string };
    url: URL;
}) {
    // In "all" scope the real band comes from ?f; otherwise it's the slug.
    const scopeSlug =
        params.slug === ALL_SCOPE ? url.searchParams.get('f') : params.slug;

    const queryKey = qk.announcement(scopeSlug ?? '', params.announcementId);
    const path = `/api/fanfare/${scopeSlug}/announcements/${params.announcementId}`;
    await startDetail(queryKey, path, {
        wait: navigating.type === 'popstate',
    });

    // Streamed: resolves after page render, no blocking
    const neighbors = Promise.all([
        fetchNeighbor(scopeSlug ?? '', params.announcementId, 'newer'),
        fetchNeighbor(scopeSlug ?? '', params.announcementId, 'older'),
    ]).then(([previous, next]) => ({ previous, next }));

    return {
        queryKey,
        path,
        announcementId: params.announcementId,
        neighbors,
    };
}
