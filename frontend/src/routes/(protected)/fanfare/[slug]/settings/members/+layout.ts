import { firstPageReady, prefetchMembers } from '#lib/prefetch.ts';

/** Start loading the members. The first page the app shows
 *  waits a moment for them: see lib/prefetch.ts. */
export async function load({ params }: { params: { slug: string } }) {
    await firstPageReady(prefetchMembers(params.slug));
    return {};
}
