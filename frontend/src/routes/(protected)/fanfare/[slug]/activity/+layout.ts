import { redirect } from '@sveltejs/kit';
import { get } from 'svelte/store';
import { ALL_SCOPE, inAggregate } from '#lib/nav.ts';
import { firstPageReady, prefetchActivity } from '#lib/prefetch.ts';
import { auth, userFanfares } from '#lib/stores/auth.ts';

/** Start loading the feed and the imminent events. The first page the app shows
 *  waits a moment for them: see lib/prefetch.ts. An account with no band at
 *  all, not even the demo, has no feed: its home is /start. */
export async function load({ params }: { params: { slug: string } }) {
    if (params.slug === ALL_SCOPE) {
        await auth.check();
        if (!get(userFanfares).some(inAggregate)) {
            throw redirect(302, '/start');
        }
    }
    await firstPageReady(prefetchActivity(params.slug));
    return {};
}
