<script lang="ts">
import { CalendarClock, Navigation } from '@lucide/svelte';
import AttendanceChip from '#lib/components/AttendanceChip.svelte';
import AttendanceCycleButton from '#lib/components/AttendanceCycleButton.svelte';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import OngoingChip from '#lib/components/OngoingChip.svelte';
import { formatEventWhen } from '#lib/eventDates.ts';
import { groupedLabel } from '#lib/eventTypes.ts';
import { showAnswer } from '#lib/feed-answers.ts';
import { formatTime } from '#lib/format.ts';
import {
    type ImminentEvent,
    imminentEvents,
    isOngoing,
    shownEnd,
} from '#lib/imminent.ts';
import { buildMapUrl } from '#lib/map.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { morphToDetail } from '#lib/view-transition.ts';

interface Props {
    events: ImminentEvent[];
    /** Several bands share the feed: each row says which one it belongs to. */
    showBand?: boolean;
}

let { events, showBand = true }: Props = $props();

// The band follows the clock: a gig that just ended leaves it, and the one
// that just started says so, while the page stays open.
let now = $state(new Date());
$effect(() => {
    const timer = setInterval(() => {
        now = new Date();
    }, 60_000);
    return () => clearInterval(timer);
});

const shown = $derived(imminentEvents(events, now));

/** The event's page, in the activity pane like the other rows of the feed. */
function eventHref(event: ImminentEvent): string {
    return showBand
        ? `/fanfare/${ALL_SCOPE}/activity/event/${event.id}?f=${event.fanfare_slug}`
        : `/fanfare/${event.fanfare_slug}/activity/event/${event.id}`;
}

/** When the event takes place, or until when once it has started. */
function when(event: ImminentEvent, ongoing: boolean): string {
    const end = ongoing ? shownEnd(event) : null;
    const time = end
        ? m.activity_until({ time: formatTime(end) })
        : formatEventWhen(event);
    return showBand ? `${event.fanfare_name} · ${time}` : time;
}
</script>

<!-- What is about to happen, at the top of the feed. Each event is a row of the
     feed, on a light background of its own where the hover shows, and spaced
     as the feed's rows. -->
{#if shown.length > 0}
	<section aria-label={m.activity_imminent()} class="mb-0.5 space-y-0.5">
		{#each shown as event (event.id)}
			{@const ongoing = isOngoing(event, now)}
			{@const label = groupedLabel(event)}
			{@const mapUrl = event.my_status ? buildMapUrl(event.location, event.gps_lat, event.gps_lon) : null}
			<!-- The transparent border is the one of the feed rows: it keeps both on the same lines. -->
			<div use:morphToDetail class="relative flex items-start gap-3 rounded-lg border-2 border-transparent px-3 py-2.5 bg-primary-500/10 hover:not-has-[.button-press:hover]:bg-primary-500/20">
				<a href={eventHref(event)} class="absolute inset-0 rounded-lg row-press" aria-label={label}></a>
				<div class="relative shrink-0">
					<span class="w-10 h-10 rounded-full grid place-items-center {ongoing ? 'bg-success-500/25 text-success-700-300' : 'bg-secondary-500/15 text-secondary-600-400'}">
						<CalendarClock size={18} />
					</span>
					{#if showBand}
						<BandAvatar
							logo={event.fanfare_logo}
							name={event.fanfare_name}
							size={20}
							class="absolute -right-1 -bottom-1 border-2 border-surface-50-950"
						/>
					{/if}
				</div>
				<div class="min-w-0 flex-1">
					<p class="flex flex-wrap items-center gap-x-2 text-sm">
						<span class="font-semibold">{label}</span>
						{#if ongoing}
							<OngoingChip />
						{/if}
						<AttendanceChip status={event.my_status} />
					</p>
					<p class="text-xs text-surface-500 mt-0.5">{when(event, ongoing)}</p>
				</div>
				{#if !event.my_status}
					<div class="relative z-10 shrink-0 self-center">
						<AttendanceCycleButton
							currentStatus={event.my_status}
							fanfareSlug={event.fanfare_slug}
							eventId={event.id}
							eventName={label}
							onStatusChange={(status) => showAnswer(event.id, status)}
						/>
					</div>
				{:else if mapUrl}
					<a
						href={mapUrl}
						target="_blank"
						rel="noopener noreferrer"
						class="relative z-10 shrink-0 self-center size-12 rounded-full grid place-items-center bg-primary-500/20 text-primary-800-200 button-press"
						aria-label={m.activity_directionsTo({ place: event.location || label })}
					>
						<Navigation size={20} aria-hidden="true" />
					</a>
				{/if}
			</div>
		{/each}
	</section>
{/if}
