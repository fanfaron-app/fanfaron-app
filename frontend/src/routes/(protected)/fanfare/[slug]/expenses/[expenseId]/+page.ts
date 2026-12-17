import { ALL_SCOPE } from '#lib/nav.ts';
import { qk, startDetail } from '#lib/query.ts';
import { navigating } from '$app/state';

/** Open the claim at once: the page reads it from the cache, or shows what
 *  the list knew until it lands. Going back, wait for it: see startDetail. */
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
    await startDetail(queryKey, path, {
        wait: navigating.type === 'popstate',
    });
    return { queryKey, path, expenseId: params.expenseId };
}
