import { firstPageReady, prefetchExpenses } from '#lib/prefetch.ts';

/** Start loading the claims. The first page the app shows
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
        prefetchExpenses(
            params.slug,
            untrack(() => new URL(url)),
        ),
    );
    return {};
}
