import { error, redirect } from '@sveltejs/kit';
import { ALL_SCOPE } from '#lib/nav.ts';
import { ApiError, ensureDetail, qk } from '#lib/query.ts';

export async function load({
    params,
    url,
}: {
    params: { slug: string; expenseId: string };
    url: URL;
}) {
    // In "all" scope the real band comes from ?f; otherwise it's the slug.
    const scopeSlug =
        params.slug === ALL_SCOPE ? url.searchParams.get('f') : params.slug;

    const qs = new URLSearchParams();
    for (const key of ['status', 'event_id', 'musician_id']) {
        const value = url.searchParams.get(key);
        if (value) qs.set(key, value);
    }
    const suffix = qs.toString() ? `?${qs}` : '';

    const queryKey = qk.expense(scopeSlug ?? '', params.expenseId, suffix);
    const path = `/api/fanfare/${scopeSlug}/expenses/${params.expenseId}${suffix}`;
    // A claim opened before shows at once, from the cache, and the page shows
    // the refreshed copy when it lands. Only one never opened waits.
    const expense = await ensureDetail(queryKey, path).catch((e: unknown) => {
        if (e instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/expenses`);
        }
        throw error(503, 'offline');
    });

    return {
        queryKey,
        path,
        expense,
        previousId: expense.previous_id as string | null,
        nextId: expense.next_id as string | null,
    };
}
