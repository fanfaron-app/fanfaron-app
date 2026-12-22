<script lang="ts">
import type { QueryKey } from '@tanstack/svelte-query';
import type { ComponentProps } from 'svelte';
import DetailGate from '#lib/components/DetailGate.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { createDetailQuery } from '#lib/detail-query.svelte.ts';
import { eventLabel, eventTypeLabel } from '#lib/eventTypes.ts';
import { findListItem } from '#lib/list-query.ts';
import { family } from '#lib/query.ts';
import { page } from '$app/state';
import EventDetail from './EventDetail.svelte';
import EventDetailSkeleton from './EventDetailSkeleton.svelte';

type DetailData = ComponentProps<typeof EventDetail>['data'];

/** The event as the API answers it. */
interface EventResponse {
    event: DetailData['event'] & { conflicts?: DetailData['conflicts'] };
    can_edit?: boolean;
    attendances: DetailData['attendances'];
    organizers: DetailData['organizers'];
    playability: DetailData['playability'];
    previous_event_id: string | null;
    next_event_id: string | null;
    setlists?: DetailData['setlists'];
    attachments?: DetailData['attachments'];
}

/** What a row of the agenda knows of an event. */
interface EventRow {
    id: string;
    name: string | null;
    event_type: string | null;
    start_date: string;
    end_date: string | null;
    all_day: boolean;
    location: string | null;
}

interface Props {
    /** The band context of the layout, and the event the load started. */
    data: Pick<DetailData, 'fanfare' | 'musician' | 'instruments'> & {
        queryKey: QueryKey;
        path: string;
        eventId: string;
    };
    /** A swipe preview, beside the page being read. */
    preview?: boolean;
    /** A swipe has committed to this preview: declare the header now, so the
     *  chrome names the panel sliding in rather than the one leaving. */
    committed?: boolean;
    backHref?: string;
}

let { data, preview = false, committed = false, backHref }: Props = $props();

const back = $derived(backHref ?? `/fanfare/${page.params.slug}/events`);

// Leaves for the list when the event is gone.
const query = createDetailQuery<EventResponse>(
    () => ({ queryKey: data.queryKey, path: data.path }),
    () => ({ href: back, enabled: !preview }),
);

// What the agenda row knew, shown while the rest loads. Read when the page
// opens on an event: the row does not change while it loads.
const seed = $derived(findListItem<EventRow>(family('events'), data.eventId));

/** The props of the event page, from the API's answer. */
function detailData(detail: EventResponse): DetailData {
    return {
        fanfare: data.fanfare,
        musician: data.musician,
        instruments: data.instruments,
        event: detail.event,
        // Board members and this event's organizers: the server decides, since
        // the same flag gates reading the private notes.
        canEdit: detail.can_edit ?? false,
        attendances: detail.attendances,
        organizers: detail.organizers,
        playability: detail.playability,
        previousEventId: detail.previous_event_id,
        nextEventId: detail.next_event_id,
        conflicts: detail.event.conflicts ?? [],
        setlists: detail.setlists ?? [],
        attachments: detail.attachments ?? [],
    };
}
</script>

<DetailGate {query} {preview}>
	{#snippet content(detail)}
		<EventDetail data={detailData(detail)} {preview} {committed} {backHref} />
	{/snippet}
	{#snippet skeleton()}
		{#if !preview || committed}
			<PageHeader
				title={seed ? eventLabel(seed) : ''}
				subtitle={seed?.name && seed.event_type ? eventTypeLabel(seed.event_type) : null}
				backHref={back}
			/>
		{/if}
		<EventDetailSkeleton {seed} />
	{/snippet}
</DetailGate>
