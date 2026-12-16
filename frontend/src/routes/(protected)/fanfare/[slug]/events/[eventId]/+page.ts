import { ALL_SCOPE } from '#lib/nav.ts';
import { qk, startDetail } from '#lib/query.ts';
import { navigating } from '$app/state';

/** Open the event at once: the page reads it from the cache, or shows a
 *  skeleton until it lands. Going back, wait for it: see startDetail. */
export async function load({
    params,
    url,
}: {
    params: { slug: string; eventId: string };
    url: URL;
}) {
    // In "all" scope the real band comes from ?f; otherwise it's the slug.
    const scopeSlug =
        params.slug === ALL_SCOPE ? url.searchParams.get('f') : params.slug;
    const queryKey = qk.event(scopeSlug ?? '', params.eventId);
    const path = `/api/fanfare/${scopeSlug}/events/${params.eventId}`;
    await startDetail(queryKey, path, {
        wait: navigating.type === 'popstate',
    });
    return { queryKey, path, eventId: params.eventId };
}
