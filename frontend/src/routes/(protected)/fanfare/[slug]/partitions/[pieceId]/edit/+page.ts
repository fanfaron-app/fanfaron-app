import { error, redirect } from '@sveltejs/kit';
import { ApiError, fetchDetail, qk } from '#lib/query.ts';

export async function load({
    params,
}: {
    params: { slug: string; pieceId: string };
}) {
    const queryKey = qk.piece(params.slug, params.pieceId);
    // fetchDetail, not ensureDetail: the form seeds itself once from this, and
    // a copy of any age could save old values back. fetchDetail still serves
    // a copy younger than staleTime (30 s).
    const piece = await fetchDetail(
        queryKey,
        `/api/fanfare/${params.slug}/pieces/${params.pieceId}`,
    ).catch((e: unknown) => {
        if (e instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/partitions`);
        }
        throw error(503, 'offline');
    });

    if (!piece.can_edit) {
        throw redirect(
            302,
            `/fanfare/${params.slug}/partitions/${params.pieceId}`,
        );
    }

    return { queryKey, piece };
}
