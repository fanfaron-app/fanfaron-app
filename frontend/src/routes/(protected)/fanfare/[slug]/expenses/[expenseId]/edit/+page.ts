import { error, redirect } from '@sveltejs/kit';
import { ApiError, fetchDetail, qk } from '#lib/query.ts';

export async function load({
    params,
}: {
    params: { slug: string; expenseId: string };
}) {
    const queryKey = qk.expense(params.slug, params.expenseId);
    // fetchDetail, not ensureDetail: the form seeds itself once from this, and
    // a copy of any age could save old values back. fetchDetail still serves
    // a copy younger than staleTime (30 s).
    const expense = await fetchDetail(
        queryKey,
        `/api/fanfare/${params.slug}/expenses/${params.expenseId}`,
    ).catch((e: unknown) => {
        if (e instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/expenses`);
        }
        throw error(503, 'offline');
    });

    return { queryKey, expense };
}
