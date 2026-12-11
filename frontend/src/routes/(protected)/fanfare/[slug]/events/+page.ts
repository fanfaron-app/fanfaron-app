import { firstPageReady, prefetchAgenda } from '#lib/prefetch.ts';

/** Start loading both sides of the agenda. The first page the app shows
 *  waits a moment for them: see lib/prefetch.ts. */
export async function load({
    params,
    url,
}: {
    params: { slug: string };
    url: URL;
}) {
    await firstPageReady(prefetchAgenda(params.slug, url.searchParams));
    return {};
}
