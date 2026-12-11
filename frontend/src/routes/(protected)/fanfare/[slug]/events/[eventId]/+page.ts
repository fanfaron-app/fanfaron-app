import { error, redirect } from '@sveltejs/kit';
import type { Attachment } from '#lib/attachments.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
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

    const queryKey = qk.event(scopeSlug ?? '', params.eventId);
    // biome-ignore lint/suspicious/noExplicitAny: raw event detail payload
    let result: any;
    try {
        // A detail opened before shows at once, from the cache, and the page
        // shows the refreshed copy when it lands. Only a detail never opened
        // waits for the network. The attendance mutation invalidates ['event']
        // to refresh an open detail.
        result = await ensureDetail(
            queryKey,
            `/api/fanfare/${scopeSlug}/events/${params.eventId}`,
        );
    } catch (e) {
        if (e instanceof ApiError) {
            throw redirect(302, `/fanfare/${params.slug}/events`);
        }
        throw error(503, 'offline');
    }

    return {
        queryKey,
        event: result.event,
        // Board members and this event's organizers: the server decides, since
        // the same flag gates reading the private notes.
        canEdit: result.can_edit as boolean,
        attendances: result.attendances,
        organizers: result.organizers as {
            musician_id: string;
            name: string;
            avatar: string | null;
            email: string | null;
            phone: string | null;
            has_left: boolean;
        }[],
        playability: result.playability,
        previousEventId: result.previous_event_id as string | null,
        nextEventId: result.next_event_id as string | null,
        conflicts: (result.event.conflicts ?? []) as {
            type: 'overlap' | 'same_day';
            event_name: string | null;
            event_type?: string | null;
            event_id: string;
            fanfare_name: string;
            fanfare_slug: string;
            fanfare_logo: string | null;
            confirmation_status: string;
            start_date: string;
            end_date: string | null;
            all_day: boolean;
            my_status: string | null;
        }[],
        setlists: (result.setlists ?? []) as {
            id: string;
            name: string;
            tune_count: number;
            duration_seconds?: number;
            untimed_count?: number;
            first_piece_id: string | null;
        }[],
        attachments: (result.attachments ?? []) as Attachment[],
    };
}
