<script lang="ts">
import {
    CalendarDays,
    ClipboardList,
    FileText,
    Lock,
    Pencil,
    Plus,
} from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import AttachmentGrid from '#lib/components/AttachmentGrid.svelte';
import AttendanceAnswer from '#lib/components/AttendanceAnswer.svelte';
import AttendanceCycleButton from '#lib/components/AttendanceCycleButton.svelte';
import EventStatusTag from '#lib/components/EventStatusTag.svelte';
import Fab from '#lib/components/Fab.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import Markdown from '#lib/components/Markdown.svelte';
import MemberAvatar from '#lib/components/MemberAvatar.svelte';
import MemberName from '#lib/components/MemberName.svelte';
import NoteCard from '#lib/components/NoteCard.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import { leaveWhenGone } from '#lib/detail-query.svelte.ts';
import { isOver, listDay, listTime } from '#lib/eventDates.ts';
import { eventLabel, shownType } from '#lib/eventTypes.ts';
import { showAnswer, showAnswerInEventLists } from '#lib/feed-answers.ts';
import { formatDayRange } from '#lib/format.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    type EventGroupDetail,
    eventGroupOptions,
} from '#lib/queries/event-groups.ts';
import { queryClient } from '#lib/query.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { page } from '$app/state';

let { data } = $props();

// The band of the group: in the list of all the bands, the scope is "all"
// and the band comes with the page.
const slug = $derived(data.fanfare.slug);
const scope = $derived(page.params.slug as string);
const groupId = $derived(page.params.groupId as string);
const eventsHref = $derived(`/fanfare/${scope}/events`);
/** The query that keeps a page in the scope of the list. */
const inScope = $derived(scope === ALL_SCOPE ? `?f=${slug}` : '');

/** The page of one of its events, in the scope of the list. */
function eventHref(eventId: string): string {
    return `/fanfare/${scope}/events/${eventId}${inScope}`;
}

const query = createQuery(() => eventGroupOptions(slug, groupId));
// A group whose last event went, or that the board deleted, is gone.
leaveWhenGone(query, () => ({
    href: eventsHref,
    queryKey: eventGroupOptions(slug, groupId).queryKey,
    enabled: true,
}));
const group = $derived(query.data);

/** "Sat, Feb 13 → Sun, Feb 14", or one day. An all-day bound is a day. */
function dates(detail: EventGroupDetail): string {
    return formatDayRange(
        { iso: detail.start_date, allDay: detail.starts_all_day },
        { iso: detail.end_date, allDay: detail.ends_all_day },
        { weekday: 'short', day: 'numeric', month: 'long', year: 'numeric' },
    );
}

/** Show my answer to one of its events at once, here and in the lists. */
function setMyStatus(eventId: string, status: string | null) {
    queryClient.setQueryData<EventGroupDetail>(
        eventGroupOptions(slug, groupId).queryKey,
        (old) =>
            old && {
                ...old,
                events: old.events.map((event) =>
                    event.id === eventId
                        ? { ...event, my_status: status }
                        : event,
                ),
            },
    );
    showAnswer(eventId, status);
    showAnswerInEventLists(eventId, status);
}

/** The group's edit page, for the board and the group's organizers. */
const editHref = $derived(
    `/fanfare/${scope}/events/groups/${groupId}/edit${inScope}`,
);

// As on an event's page, editing is the FAB on a phone and a header action
// on a wide screen. A new event in the group, the board's as every new event
// is, stays in the header on every screen.
const actions = $derived<HeaderAction[]>([
    ...(group?.can_manage
        ? [
              {
                  icon: Plus,
                  label: m.eventGroups_newEvent(),
                  href: `/fanfare/${slug}/events/new?group=${groupId}`,
                  primary: true,
              },
          ]
        : []),
    ...(group?.can_edit
        ? [{ icon: Pencil, label: m.eventGroups_edit(), href: editHref }]
        : []),
]);
</script>

<svelte:head>
	<title>{group?.name ?? m.eventGroups_kind()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader
	title={group?.name ?? ''}
	subtitle={m.eventGroups_kind()}
	backHref={eventsHref}
	{actions}
/>

{#if query.isPending}
	<SkeletonList count={3} />
{:else if !group}
	<LoadFailure retry={() => query.refetch()} />
{:else}
	<div class="space-y-4">
		<h1 class="sr-only">{group.name}</h1>
		<div>
			<div class="flex min-h-14 items-center gap-4 px-3 py-1">
				<CalendarDays size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
				<span class="min-w-0 flex-1">{dates(group)}</span>
			</div>
			{#if group.organizers.length > 0}
				<!-- Not a row to tap: each organizer opens their own card. -->
				<div class="flex min-h-14 items-center gap-4 px-3 py-1" data-group-organizers>
					<ClipboardList size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
					<div class="min-w-0 flex-1">
						<span class="block text-sm text-surface-600-400">{m.eventGroups_organizers({ count: group.organizers.length })}</span>
						<div class="flex flex-wrap items-center gap-x-3 gap-y-1">
							{#each group.organizers as organizer (organizer.musician_id)}
								{@const person = {
									musicianId: organizer.musician_id,
									name: organizer.name,
									avatar: organizer.avatar,
									email: organizer.email,
									phone: organizer.phone,
									hasLeft: organizer.has_left,
								}}
								<div class="flex items-center gap-1">
									<MemberAvatar {slug} {person} besideName />
									<MemberName {slug} {person} />
								</div>
							{/each}
						</div>
					</div>
				</div>
			{/if}
		</div>

		<section aria-labelledby="group-events" class="space-y-1">
			<h2 id="group-events" class="px-3 text-base font-semibold">{m.eventGroups_events()}</h2>
			<ul class="space-y-0.5" role="list">
				{#each group.events as event (event.id)}
					{@const day = listDay(event)}
					{@const cancelled = event.confirmation_status === 'CANCELLED'}
					<li data-group-event={event.id} class="relative flex items-center gap-1 rounded-lg hover:not-has-[.button-press:hover]:bg-surface-100-900">
						<a href={eventHref(event.id)} class="flex min-w-0 flex-1 items-center gap-1 rounded-lg py-2 row-press">
							<time datetime={event.start_date} class="flex w-12 shrink-0 flex-col items-center leading-tight">
								<span class="text-xs font-semibold text-surface-600-400">{day.weekday}</span>
								<span class="{day.day.length > 2 ? 'text-base' : 'text-xl'} font-semibold">{day.day}</span>
							</time>
							<span class="min-w-0 flex-1 px-1">
								<span class="block line-clamp-2 font-medium {cancelled ? 'text-surface-600-400' : ''}">
									{eventLabel(event)}
									<EventStatusTag status={event.confirmation_status} />
								</span>
								<span class="block truncate text-sm text-surface-600-400">
									{[listTime(event), shownType(event), event.location].filter(Boolean).join(' · ')}
								</span>
							</span>
						</a>
						<span class="relative z-10 flex min-w-14 shrink-0 justify-center pr-2 text-sm">
							{#if cancelled}
								<!-- Nothing to answer on a cancelled event. -->
							{:else if isOver(event)}
								<AttendanceAnswer status={event.my_status} instrumentKind={event.my_alternate_instrument_kind} />
							{:else}
								<AttendanceCycleButton
									currentStatus={event.my_status}
									fanfareSlug={slug}
									eventId={event.id}
									eventName={eventLabel(event)}
									alternateKind={event.my_alternate_instrument_kind}
									onStatusChange={(status) => setMyStatus(event.id, status)}
								/>
							{/if}
						</span>
					</li>
				{/each}
			</ul>
		</section>

		{#if group.private_notes}
			<NoteCard
				title={m.eventGroups_privateNotes()}
				readers={m.eventGroups_privateNotesReaders()}
				icon={Lock}
				filled
				remember={{ note: `group-${group.id}:private`, text: group.private_notes }}
			>
				<Markdown content={group.private_notes} class="text-sm" />
			</NoteCard>
		{/if}
		{#if group.notes}
			<NoteCard
				title={m.eventGroups_notes()}
				icon={FileText}
				remember={{ note: `group-${group.id}:public`, text: group.notes }}
			>
				<Markdown content={group.notes} class="text-sm" />
			</NoteCard>
		{/if}
		{#if group.attachments.length > 0}
			<AttachmentGrid attachments={group.attachments} label={m.eventGroups_files()} />
		{/if}
	</div>
{/if}

{#if group?.can_edit}
	<Fab href={editHref} label={m.eventGroups_edit()}>
		{#snippet icon()}
			<Pencil size={24} />
		{/snippet}
	</Fab>
{/if}
