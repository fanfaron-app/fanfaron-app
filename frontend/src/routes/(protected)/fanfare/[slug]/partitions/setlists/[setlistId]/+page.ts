import { error, redirect } from '@sveltejs/kit';
import { ALL_SCOPE } from '#lib/nav.ts';
import { ApiError, ensureDetail, qk } from '#lib/query.ts';

export async function load({
    params,
    url,
}: {
    params: { slug: string; setlistId: string };
    url: URL;
}) {
    // In "all" scope the real band comes from ?f; otherwise it's the slug.
    const scopeSlug =
        params.slug === ALL_SCOPE ? url.searchParams.get('f') : params.slug;

    const queryKey = qk.setlist(scopeSlug ?? '', params.setlistId);
    const path = `/api/fanfare/${scopeSlug}/setlists/${params.setlistId}`;
    // A setlist opened before shows at once, from the cache, and the page
    // shows the refreshed copy when it lands. Only one never opened waits.
    const setlist = await ensureDetail(queryKey, path).catch((e: unknown) => {
        if (e instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/partitions/setlists`);
        }
        throw error(503, 'offline');
    });

    return { queryKey, path, setlist };
}
