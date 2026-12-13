import { error, redirect } from '@sveltejs/kit';
import { eventRefLabel, groupedLabel } from '#lib/eventTypes.ts';
import { DRILL_DOWN_STATUSES, NO_EVENT } from '#lib/expenses.ts';
import { formatDay } from '#lib/format.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { ApiError, ensureDetail, qk } from '#lib/query.ts';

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
    // The list and the event (for the title) do not depend on each other:
    // fetched together. Both go through the cache, so neither waits once seen.
    // The event is best-effort: an event with no claims yet has no name in the
    // list, and a failure falls back to the claim's own event_name.
    // The claims with no event have no event to read.
    const noEvent = params.eventId === NO_EVENT;
    const [listResult, eventResult] = await Promise.allSettled([
        ensureDetail(queryKey, path),
        noEvent
            ? Promise.resolve(null)
            : ensureDetail(
                  qk.event(scopeSlug ?? '', params.eventId),
                  `/api/fanfare/${scopeSlug}/events/${params.eventId}`,
              ),
    ]);
    if (listResult.status === 'rejected') {
        if (listResult.reason instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/expenses/by-event`);
        }
        throw error(503, 'offline');
    }
    const body: {
        items: {
            event_name: string | null;
            event_type?: string | null;
            event_group_name?: string | null;
        }[];
    } = listResult.value;
    const event =
        eventResult.status === 'fulfilled' ? eventResult.value?.event : null;
    const eventName = noEvent
        ? m.expenses_noEvent()
        : event
          ? groupedLabel(event)
          : body.items[0]
            ? eventRefLabel(body.items[0])
            : '';

    // Several events share a name ("Rehearsal"): the title carries the day.
    const eventDay = event?.start_date
        ? formatDay(event.start_date, event.all_day)
        : '';

    return {
        queryKey,
        path,
        claims: body.items,
        eventId: params.eventId,
        eventName,
        eventDay,
        noEvent,
    };
}
