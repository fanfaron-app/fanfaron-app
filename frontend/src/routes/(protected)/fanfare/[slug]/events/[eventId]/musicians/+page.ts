import { error, redirect } from '@sveltejs/kit';
import { ApiError, ensureDetail, qk } from '#lib/query.ts';

/** The event the musician list belongs to. It is the event page's own detail,
 *  so a list opened from the event shows at once, from the cache. */
export async function load({
    params,
}: {
    params: { slug: string; eventId: string };
}) {
    const queryKey = qk.event(params.slug, params.eventId);
    // biome-ignore lint/suspicious/noExplicitAny: raw event detail payload
    let detail: any;
    try {
        detail = await ensureDetail(
            queryKey,
            `/api/fanfare/${params.slug}/events/${params.eventId}`,
        );
    } catch (e) {
        if (e instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/events`);
        }
        throw error(503, 'offline');
    }
    // The key lets the events layout read the neighbours off the cache.
    return { detail, queryKey };
}
