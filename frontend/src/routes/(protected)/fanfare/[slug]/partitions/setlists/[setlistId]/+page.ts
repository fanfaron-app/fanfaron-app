import { ALL_SCOPE } from '#lib/nav.ts';
import { qk, startDetail } from '#lib/query.ts';
import { navigating } from '$app/state';

/** Open the setlist at once: the page reads it from the cache, or shows a
 *  skeleton until it lands. Going back, wait for it: see startDetail. */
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
    await startDetail(queryKey, path, {
        wait: navigating.type === 'popstate',
    });
    return { queryKey, path, setlistId: params.setlistId };
}
