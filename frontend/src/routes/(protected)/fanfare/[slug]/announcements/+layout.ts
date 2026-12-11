import { firstPageReady, prefetchAnnouncements } from '#lib/prefetch.ts';

/** Start loading the announcements. The first page the app shows
 *  waits a moment for them: see lib/prefetch.ts. */
export async function load({ params }: { params: { slug: string } }) {
    await firstPageReady(prefetchAnnouncements(params.slug));
    return {};
}
