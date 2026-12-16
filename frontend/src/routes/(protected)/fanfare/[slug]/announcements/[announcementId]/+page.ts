import { apiFetch } from '#lib/api.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { qk, startDetail } from '#lib/query.ts';
import { navigating } from '$app/state';

async function fetchNeighbor(
    slug: string | null,
    announcementId: string,
    direction: 'newer' | 'older',
) {
    try {
        const response = await apiFetch(
            `/api/fanfare/${slug}/announcements?around_id=${announcementId}&direction=${direction}&limit=1`,
        );
        if (!response.ok) return null;
        const body = await response.json();
        return body.items[0] ?? null;
    } catch {
        return null;
    }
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
        fetchNeighbor(scopeSlug, params.announcementId, 'newer'),
        fetchNeighbor(scopeSlug, params.announcementId, 'older'),
    ]).then(([previous, next]) => ({ previous, next }));

    return {
        queryKey,
        path,
        announcementId: params.announcementId,
        neighbors,
    };
}
