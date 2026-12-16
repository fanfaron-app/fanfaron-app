import { error, redirect } from '@sveltejs/kit';
import { DRILL_DOWN_STATUSES } from '#lib/expenses.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { ApiError, fetchDetail, qk, queryClient } from '#lib/query.ts';

export async function load({
    params,
    url,
}: {
    params: { slug: string; musicianId: string };
    url: URL;
}) {
    // In "all" scope the real band comes from ?f; otherwise it's the slug.
    const scopeSlug =
        params.slug === ALL_SCOPE ? url.searchParams.get('f') : params.slug;

    const qs = new URLSearchParams();
    qs.set('musician_id', params.musicianId);
    qs.set('status', DRILL_DOWN_STATUSES);
    qs.set('limit', '100');

    const queryKey = qk.expenses(scopeSlug ?? '', {
        view: 'by-musician',
        musicianId: params.musicianId,
    });
    let body: { items: { musician_name?: string }[] };
    try {
        // fetchDetail, not ensureDetail: the page seeds the amounts the board
        // edits before reimbursing from this list, and a refresh landing
        // during the edit would overwrite them. Like the edit pages, it still
        // serves a copy younger than staleTime (30 s).
        body = await fetchDetail(
            queryKey,
            `/api/fanfare/${scopeSlug}/expenses?${qs}`,
        );
    } catch (e) {
        if (e instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/expenses/by-musician`);
        }
        throw error(503, 'offline');
    }

    // The name normally comes from the first claim, but a musician with no
    // expense has none — fall back to the roster so the header keeps a title.
    let musicianName: string = body.items[0]?.musician_name ?? '';
    if (!musicianName) {
        let roster: { id: string; user_name: string }[] | null = null;
        try {
            // A fresh copy: a musician added a moment ago is not in the
            // cached one, and would be sent back to the directory. Not the
            // one saved on the device either.
            roster = await queryClient.fetchQuery({
                ...musiciansOptions(scopeSlug ?? ''),
                staleTime: 0,
                persister: undefined,
            });
        } catch {
            // The header goes without a name.
        }
        const found = roster?.find((r) => r.id === params.musicianId);
        if (found) musicianName = found.user_name;
        // A musician the band does not have: back to the directory, as for
        // any other address the API refuses.
        else if (roster) {
            throw redirect(302, `/fanfare/${params.slug}/expenses/by-musician`);
        }
    }

    return {
        queryKey,
        claims: body.items,
        musicianId: params.musicianId,
        musicianName,
    };
}
