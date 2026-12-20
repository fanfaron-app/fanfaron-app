import { error, redirect } from '@sveltejs/kit';
import { ALL_SCOPE } from '#lib/nav.ts';
import { ApiError, fetchDetail, qk } from '#lib/query.ts';
import { requireBoard } from '#lib/route-guards.ts';

export async function load({
    params,
    url,
    parent,
    untrack,
}: {
    params: { slug: string; setlistId: string };
    url: URL;
    parent: () => Promise<{ musician?: { is_board: boolean } | null }>;
    untrack: <T>(fn: () => T) => T;
}) {
    // In "all" scope the real band comes from ?f; otherwise it's the slug.
    const scopeSlug =
        params.slug === ALL_SCOPE ? url.searchParams.get('f') : params.slug;

    // Only the board edits setlists: anyone else gets the read view. Not run
    // again when the band's context changes: the page's data would go back to
    // this load's copy, over the changes on their way to the server.
    const { musician } = await untrack(() => parent());
    requireBoard(
        musician,
        params.slug === ALL_SCOPE
            ? `/fanfare/${ALL_SCOPE}/partitions/setlists/${params.setlistId}?f=${scopeSlug}`
            : `/fanfare/${params.slug}/partitions/setlists/${params.setlistId}`,
    );

    const queryKey = qk.setlist(scopeSlug ?? '', params.setlistId);
    // fetchDetail, not startDetail: the form seeds itself once from this, and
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
