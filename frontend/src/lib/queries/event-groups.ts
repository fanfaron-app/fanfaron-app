import { queryOptions } from '@tanstack/svelte-query';
import type { Attachment } from '#lib/attachments.ts';
import type { GroupRef } from '#lib/event-groups.ts';
import { apiQuery, family, qk, queryClient } from '#lib/query.ts';

/** A group of events: a festival, a weekend, a tour. */
export interface EventGroupSummary extends GroupRef {
    /** When its first event starts. */
    start_date: string;
    /** Its first event takes whole days: its start is a day at 00:00 UTC. */
    starts_all_day: boolean;
    /** The end of its last event, or its start when it has none. */
    end_date: string;
    /** The event that ends it takes whole days. */
    ends_all_day: boolean;
    /** When its last event is over: until then, it is still to come. */
    ends_at: string;
    event_count: number;
}

/** An event of a group, as its page lists it. */
export interface EventGroupEvent {
    id: string;
    name: string | null;
    start_date: string;
    end_date: string | null;
    all_day: boolean;
    ends_at: string;
    location: string | null;
    event_type: string | null;
    confirmation_status: string;
    my_status: string | null;
    my_alternate_instrument_kind?: string | null;
    group?: GroupRef | null;
    /** Only the board gets the drafts. */
    is_draft?: boolean;
}

/** Someone who runs a group: they edit it and each of its events. */
export interface EventGroupOrganizer {
    musician_id: string;
    name: string;
    avatar: string | null;
    email: string | null;
    phone: string | null;
    has_left: boolean;
}

/** A group with its notes, files, organizers and events, in their order. */
export interface EventGroupDetail extends EventGroupSummary {
    notes: string | null;
    /** Null unless the reader edits the group. */
    private_notes: string | null;
    organizers: EventGroupOrganizer[];
    attachments: Attachment[];
    /** The reader edits the group: the board, or one of its organizers. */
    can_edit: boolean;
    /** The reader also names its organizers, deletes it and makes events in
     *  it: the board. */
    can_manage: boolean;
    events: EventGroupEvent[];
}

/** An event "Add events" offers, with the group it is in, if any. */
export interface EventGroupCandidate {
    id: string;
    name: string | null;
    event_type: string | null;
    start_date: string;
    end_date: string | null;
    all_day: boolean;
    confirmation_status: string;
    group: GroupRef | null;
    /** Only the board gets the drafts. */
    is_draft?: boolean;
}

/** Every group of a band, the latest to end first. */
export function eventGroupsOptions(slug: string) {
    return queryOptions({
        queryKey: qk.eventGroups(slug),
        queryFn: () =>
            apiQuery<EventGroupSummary[]>(`/api/fanfare/${slug}/event-groups`),
    });
}

/** A group of a band, with its events and my answer to each. */
export function eventGroupOptions(slug: string, id: string) {
    return queryOptions({
        queryKey: qk.eventGroup(slug, id),
        queryFn: () =>
            apiQuery<EventGroupDetail>(
                `/api/fanfare/${slug}/event-groups/${id}`,
            ),
    });
}

/** Read the groups again: an event joined one, left one, or a group changed. */
export function refreshEventGroups(): void {
    void queryClient.invalidateQueries({ queryKey: family('eventGroups') });
    void queryClient.invalidateQueries({ queryKey: family('eventGroup') });
}
