import { redirect } from '@sveltejs/kit';
import { ALL_SCOPE } from '#lib/nav.ts';
import { firstPageReady, prefetchMatrix } from '#lib/prefetch.ts';

/** Send the aggregated scope back to the agenda, and start loading both
 *  sides of the table. */
export async function load({
    params,
    url,
}: {
    params: { slug: string };
    url: URL;
}) {
    // The attendance matrix is per-band. In the aggregated "all" scope the user
    // picks a band from the events list (FanfarePicker), so a direct hit here
    // has no band context and would render band-less; send them back instead.
    if (params.slug === ALL_SCOPE) {
        throw redirect(302, '/fanfare/all/events');
    }
    // Start loading both sides of the table. The first page the app shows
    // waits a moment for them: see lib/prefetch.ts.
    await firstPageReady(prefetchMatrix(params.slug, url.searchParams));
    return {};
}
