import { error, redirect } from '@sveltejs/kit';
import { ALL_SCOPE } from '#lib/nav.ts';
import { ApiError, fetchDetail, qk } from '#lib/query.ts';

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
    // fetchDetail, not ensureDetail: the form seeds itself once from this, and
    // a copy of any age could save old values back. fetchDetail still serves
    // a copy younger than staleTime (30 s).
    const setlist = await fetchDetail(
        queryKey,
        `/api/fanfare/${scopeSlug}/setlists/${params.setlistId}`,
    ).catch((e: unknown) => {
        if (e instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/partitions/setlists`);
        }
        throw error(503, 'offline');
    });

    return { queryKey, setlist };
}
