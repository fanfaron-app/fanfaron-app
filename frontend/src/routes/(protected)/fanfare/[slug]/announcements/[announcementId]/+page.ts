import { error, redirect } from '@sveltejs/kit';
import { apiFetch } from '#lib/api.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { ApiError, ensureDetail, qk } from '#lib/query.ts';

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
    let announcement: unknown;
    try {
        // A detail opened before shows at once, from the cache, and the page
        // shows the refreshed copy when it lands. Only one never opened waits
        // for the network.
        announcement = await ensureDetail(queryKey, path);
    } catch (e) {
        if (e instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/announcements`);
        }
        throw error(503, 'offline');
    }

    // Streamed: resolves after page render, no blocking
    const neighbors = Promise.all([
        fetchNeighbor(scopeSlug, params.announcementId, 'newer'),
        fetchNeighbor(scopeSlug, params.announcementId, 'older'),
    ]).then(([previous, next]) => ({ previous, next }));

    return { queryKey, path, announcement, neighbors };
}
