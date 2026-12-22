<script lang="ts">
import type { QueryKey } from '@tanstack/svelte-query';
import DetailGate from '#lib/components/DetailGate.svelte';
import type { ExpenseItem } from '#lib/components/ExpenseList.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { cachedDetail, createDetailQuery } from '#lib/detail-query.svelte.ts';
import { eventRefLabel, groupedLabel } from '#lib/eventTypes.ts';
import { NO_EVENT } from '#lib/expenses.ts';
import { formatDay } from '#lib/format.ts';
import { findListItem } from '#lib/list-query.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { family } from '#lib/query.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import { page } from '$app/state';
import EventClaims from './EventClaims.svelte';
import EventClaimsSkeleton from './EventClaimsSkeleton.svelte';

/** What an event says of itself, where the page reads its name and day. */
interface EventRef {
    event_name: string | null;
    event_type?: string | null;
    event_group_name?: string | null;
    event_start_date: string | null;
    event_all_day: boolean;
}

/** What a row of the directory by event knows. */
interface DirectoryRow extends EventRef {
    /** None on the row that gathers the claims with no event. */
    event_id: string | null;
    claim_count: number;
}

interface Props {
    /** The band context of the layout, and the claims the load started. */
    data: {
        fanfare: { slug: string };
        musician?: { is_board: boolean };
        queryKey: QueryKey;
        path: string;
        /** The event's own cache entry, where its name is when no claim
         *  says it. None for the claims with no event. */
        eventKey: QueryKey | null;
        eventId: string;
        noEvent: boolean;
    };
}

let { data }: Props = $props();

const fanfareSlug = $derived(data.fanfare.slug);
const isAll = $derived(page.params.slug === ALL_SCOPE);
// A member reaches this page from the activity feed, and the server sends them
// their own claims only. As in the expenses layout, the band's own musician
// says who is on its board, and the bands list does in the "all" scope.
const isBoard = $derived(
    isAll
        ? ($userFanfares.find((f) => f.slug === fanfareSlug)?.is_board ?? false)
        : (data.musician?.is_board ?? false),
);
// The events directory is the board's: a member goes back to their claims.
const back = $derived(
    isBoard
        ? `/fanfare/${page.params.slug}/expenses/by-event`
        : `/fanfare/${page.params.slug}/expenses`,
);

// Leaves when the list is no longer ours to read (403).
const query = createDetailQuery<{ items: ExpenseItem[] }>(
    () => ({ queryKey: data.queryKey, path: data.path }),
    () => ({ href: back, enabled: true }),
);

// What the directory row knew, shown while the claims load. Only its rows
// count claims: the claims under the same prefix carry an event id too.
const row = $derived(
    findListItem<DirectoryRow>(family('expenses'), data.eventId, (r) =>
        'claim_count' in r ? (r.event_id ?? NO_EVENT) : undefined,
    ),
);
const event = cachedDetail<{
    event: {
        name?: string | null;
        event_type?: string | null;
        group?: { name: string } | null;
        start_date?: string | null;
        all_day: boolean;
    };
}>(() => data.eventKey ?? undefined);

/** The name and the day of the event: several events share a name
 *  ("Rehearsal"), so the title carries the day. The event says them, or
 *  else the directory row, or else a claim. */
function eventTitle(claims: ExpenseItem[] | undefined): {
    name: string;
    day: string;
} {
    if (data.noEvent) return { name: m.expenses_noEvent(), day: '' };
    const detail = event.data?.event;
    if (detail) {
        return {
            name: groupedLabel(detail),
            day: detail.start_date
                ? formatDay(detail.start_date, detail.all_day)
                : '',
        };
    }
    const ref: EventRef | undefined = row ?? claims?.[0];
    if (!ref) return { name: '', day: '' };
    return {
        name: eventRefLabel(ref),
        day: ref.event_start_date
            ? formatDay(ref.event_start_date, ref.event_all_day)
            : '',
    };
}

const known = $derived(eventTitle(undefined));
</script>

<DetailGate {query}>
	{#snippet content(list)}
		{@const title = eventTitle(list.items)}
		<EventClaims
			data={{ fanfare: data.fanfare, claims: list.items, eventName: title.name, eventDay: title.day, noEvent: data.noEvent }}
			{isBoard}
			backHref={back}
		/>
	{/snippet}
	{#snippet skeleton()}
		<PageHeader title={known.day ? `${known.name} · ${known.day}` : known.name} backHref={back} />
		<EventClaimsSkeleton claims={row?.claim_count} />
	{/snippet}
</DetailGate>
