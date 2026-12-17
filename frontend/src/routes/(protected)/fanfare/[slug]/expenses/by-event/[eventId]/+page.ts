import { DRILL_DOWN_STATUSES, NO_EVENT } from '#lib/expenses.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { loadDetail, qk, startDetail } from '#lib/query.ts';
import { navigating } from '$app/state';

/** Open the claims of an event at once: the page reads them from the cache,
 *  or shows what the directory knew until they land. Going back, wait for
 *  them: see startDetail. */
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

    const qs = new URLSearchParams();
    qs.set('event_id', params.eventId);
    qs.set('status', DRILL_DOWN_STATUSES);
    qs.set('limit', '100');

    const queryKey = qk.expenses(scopeSlug ?? '', {
        view: 'by-event',
        eventId: params.eventId,
    });
    const path = `/api/fanfare/${scopeSlug}/expenses?${qs}`;
    // The claims with no event have no event to read. Otherwise the event
    // names the page when no claim does: an event with no claims yet. Best
    // effort, and not awaited.
    const noEvent = params.eventId === NO_EVENT;
    const eventKey = noEvent ? null : qk.event(scopeSlug ?? '', params.eventId);
    if (eventKey) {
        void loadDetail(
            eventKey,
            `/api/fanfare/${scopeSlug}/events/${params.eventId}`,
        );
    }
    await startDetail(queryKey, path, {
        wait: navigating.type === 'popstate',
    });

    return { queryKey, path, eventKey, eventId: params.eventId, noEvent };
}
