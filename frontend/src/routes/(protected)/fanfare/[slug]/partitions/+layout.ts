import { firstPageReady, prefetchPartitions } from '#lib/prefetch.ts';

/** Start loading the pieces, or the setlists. The first page the app shows
 *  waits a moment for them: see lib/prefetch.ts. */
export async function load({
    params,
    url,
    untrack,
}: {
    params: { slug: string };
    url: URL;
    untrack: <T>(fn: () => T) => T;
}) {
    // Read untracked: the lists start on entering the section, and a move
    // inside it must not run this again.
    await firstPageReady(
        prefetchPartitions(
            params.slug,
            untrack(() => url.pathname),
        ),
    );
    return {};
}
