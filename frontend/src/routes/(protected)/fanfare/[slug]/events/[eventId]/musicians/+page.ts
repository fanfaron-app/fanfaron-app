import { error, redirect } from '@sveltejs/kit';
import { ApiError, qk, queryClient, startDetail } from '#lib/query.ts';

/** The event the musician list belongs to. It is the event page's own detail,
 *  so a list opened from the event shows at once, from the cache, and follows
 *  the same rules (startDetail). The list reads the detail in its load: the
 *  load waits for it when there is no copy. */
export async function load({
    params,
}: {
    params: { slug: string; eventId: string };
}) {
    const queryKey = qk.event(params.slug, params.eventId);
    await startDetail(
        queryKey,
        `/api/fanfare/${params.slug}/events/${params.eventId}`,
        { wait: true },
    );
    const state = queryClient.getQueryState(queryKey);
    if (state?.data === undefined) {
        if (state?.error instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/events`);
        }
        throw error(503, 'offline');
    }
    // biome-ignore lint/suspicious/noExplicitAny: raw event detail payload
    const detail: any = state.data;
    // The key lets the events layout read the neighbours off the cache.
    return { detail, queryKey };
}
