<script module lang="ts">
import { SvelteMap } from 'svelte/reactivity';

/** The groups the reader folded or unfolded, by id. Kept for the session, so
 *  the agenda comes back as it was left; a reload starts again from the
 *  rule: the others open while one of their events waits for an answer, or
 *  holds the event shown. */
const folds = new SvelteMap<string, boolean>();
</script>

<script lang="ts">
import { CalendarDays, Check, Clock } from '@lucide/svelte';
import { createInfiniteQuery } from '@tanstack/svelte-query';
import { tick, untrack } from 'svelte';
import { quintOut } from 'svelte/easing';
import { MediaQuery } from 'svelte/reactivity';
import { slide } from 'svelte/transition';
import {
    AGENDA_TODAY,
    AgendaScroll,
    agendaMonths,
    agendaSides,
} from '#lib/agenda.svelte.ts';
import { ONE_PANE } from '#lib/breakpoints.ts';
import AnswerRing from '#lib/components/AnswerRing.svelte';
import AttendanceAnswer from '#lib/components/AttendanceAnswer.svelte';
import AttendanceCycleButton from '#lib/components/AttendanceCycleButton.svelte';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import EventStatusTag from '#lib/components/EventStatusTag.svelte';
import type { InfinitePage } from '#lib/components/InfiniteList.svelte';
import LinearProgress from '#lib/components/LinearProgress.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import NoEvents from '#lib/components/NoEvents.svelte';
import OngoingChip from '#lib/components/OngoingChip.svelte';
import TodayChip from '#lib/components/TodayChip.svelte';
import TodayMark from '#lib/components/TodayMark.svelte';
import { clashBands, clashState, groupClashes } from '#lib/conflict-groups.ts';
import { foldDuration } from '#lib/fold-motion.ts';
import { listedStatus, passesFilters } from '#lib/event-filters.ts';
import {
    answerCounts,
    awaitingMyAnswer,
    type GroupBlock,
    type GroupRef,
    gatherGroups,
    ringArcs,
} from '#lib/event-groups.ts';
import {
    formatEventWhen,
    isOver,
    isUnderway,
    listDay,
    listTime,
} from '#lib/eventDates.ts';
import { eventLabel, eventRefLabel, shownType } from '#lib/eventTypes.ts';
import { showAnswerInEventLists } from '#lib/feed-answers.ts';
import { formatDate, formatEventDay } from '#lib/format.ts';
import { listQueryOptions, narrowedRows } from '#lib/list-query.ts';
import { eventListSource } from '#lib/list-sources.ts';
import { revealWhenLoaded } from '#lib/load-reveal.svelte.ts';
import * as m from '#lib/paraglide/messages.js';
import { setHeaderRest } from '#lib/stores/headerRest.svelte.ts';
import { morphToDetail } from '#lib/view-transition.ts';
import { afterNavigate, beforeNavigate } from '$app/navigation';
import { page } from '$app/state';

interface ConflictItem {
    type: 'overlap' | 'same_day';
    event_name: string | null;
    event_group_name?: string | null;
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
}

interface EventListItem {
    id: string;
    name: string | null;
    start_date: string;
    end_date: string | null;
    all_day: boolean;
    /** When the event is over, by the server's rule. */
    ends_at: string;
    location: string | null;
    event_type: string | null;
    confirmation_status: string;
    my_status: string | null;
    /** The instrument of my answer, when it is not my main one. */
    my_alternate_instrument_kind?: string | null;
    conflicts: ConflictItem[];
    fanfare_name?: string;
    fanfare_slug?: string;
    fanfare_logo?: string | null;
    /** When the board deleted it. Only the board gets deleted events, on
     *  demand. Absent from an older copy. */
    deleted_at?: string | null;
    /** Whether the board still prepares it. Only the board gets the drafts. */
    is_draft?: boolean;
    /** The festival, weekend or tour the event is part of. */
    group?: GroupRef | null;
}

interface Props {
    fanfareSlug: string;
    currentEventId?: string;
    filterStatuses: string[];
    filterTypeIds: string[];
    /** Whether the rows show their clashes with the other bands. */
    showConflicts?: boolean;
    /** Whether the list may show the drafts and the deleted events. */
    board?: boolean;
    /** Aggregated "all bands" mode: fetch /api/auth/events, show a fanfare
     *  name on each item and link it to its own band. */
    aggregated?: boolean;
    /** Bring back the default filters, from the empty list. */
    onResetFilters?: () => void;
    /** The box the list scrolls in beside the detail. Below that width, the
     *  page scrolls. */
    pane?: HTMLElement;
    /** An event the first page of each side reaches: the agenda was opened
     *  on it, and it may be far from today. Back to today clears it. */
    through?: string | null;
}

let {
    fanfareSlug,
    currentEventId,
    filterStatuses,
    filterTypeIds,
    showConflicts = true,
    board = false,
    aggregated = false,
    onResetFilters,
    pane,
    through = $bindable(null),
}: Props = $props();

// A band switch or filter change is a new query key (cold, skeleton); a
// mutation invalidating ['events'] refetches in place (warm).
const scope = $derived(aggregated ? 'all' : fanfareSlug);
const filters = $derived({
    statuses: filterStatuses,
    typeIds: filterTypeIds,
    through,
});
const endedSource = $derived(
    eventListSource<EventListItem>(scope, { filter: 'ended', ...filters }),
);
const upcomingSource = $derived(
    eventListSource<EventListItem>(scope, { filter: 'upcoming', ...filters }),
);

/** The infinite query of a side of the agenda. New filters keep the rows
 *  shown, minus those they leave out, until their own rows come. Not when the
 *  agenda opens on another event: it loads up to that event, and opens on it
 *  once loaded. */
function sideQuery(
    side: 'ended' | 'upcoming',
    source: () => typeof endedSource,
) {
    return createInfiniteQuery(() => ({
        ...listQueryOptions(source().queryKey, source().queryFn),
        placeholderData: narrowedRows<
            InfinitePage<EventListItem>,
            string | number | null
        >(
            (key) => {
                const shown = key[2] as {
                    filter?: string;
                    through?: string;
                } | null;
                return (
                    key[1] === scope &&
                    shown?.filter === side &&
                    shown?.through === (through ?? undefined)
                );
            },
            (page) => ({
                ...page,
                items: page.items.filter((event) =>
                    passesFilters(event, {
                        statuses: filterStatuses,
                        typeIds: filterTypeIds,
                    }),
                ),
            }),
            (page) => page.items.length,
        ),
    }));
}
const ended = sideQuery('ended', () => endedSource);
const upcoming = sideQuery('upcoming', () => upcomingSource);
/** Rows of the old filters show while those of the new ones load. */
const refreshing = $derived(
    ended.isPlaceholderData || upcoming.isPlaceholderData,
);

const sides = $derived(
    agendaSides(
        ended.data?.pages.flatMap((page) => page.items) ?? [],
        upcoming.data?.pages.flatMap((page) => page.items) ?? [],
    ),
);
const months = $derived(agendaMonths(sides.above, sides.below));

/** The day a row shows, to tell whether two events show on the same day. */
function shownDay(event: EventListItem): string {
    const { weekday, day } = listDay(event);
    return `${weekday} ${day}`;
}

/** The months as shown. The events of a group show as one block. With all
 *  the bands, both events of a clash are in the list: they are shown once,
 *  together, unless the clashes are hidden. */
const shownMonths = $derived(
    gatherGroups(months).map((group) => ({
        ...group,
        entries:
            aggregated && showConflicts
                ? groupClashes(group.entries, shownDay)
            : group.entries,
    })),
);

/** The group whose page shows beside the list. */
const currentGroupId = $derived(page.params.groupId);

/** The page of a group, in the scope of the list. */
function groupHref(block: GroupBlock<EventListItem>): string {
    return aggregated
        ? `/fanfare/all/events/groups/${block.group.id}?f=${block.events[0].fanfare_slug}`
        : `/fanfare/${fanfareSlug}/events/groups/${block.group.id}`;
}


/** Whether a group shows its events. */
function groupOpen(block: GroupBlock<EventListItem>): boolean {
    return (
        folds.get(block.group.id) ??
        (awaitingMyAnswer(block.all).length > 0 ||
            block.all.some((event) => event.id === currentEventId) ||
            // A folded group does not say that it holds a draft, nor a deleted
            // event, shown on demand only.
            block.events.some((event) => event.deleted_at || event.is_draft))
    );
}

/** "Jan 30 → Feb 1": the days of a group cut by a change of month. */
function span(events: EventListItem[]): string {
    const day = (iso: string, allDay: boolean) =>
        formatEventDay(iso, allDay, { day: 'numeric', month: 'short' });
    const first = events[0];
    const last = events.reduce((latest, event) =>
        (event.end_date ?? event.start_date) >
        (latest.end_date ?? latest.start_date)
            ? event
            : latest,
    );
    return `${day(first.start_date, first.all_day)} → ${day(last.end_date ?? last.start_date, last.all_day)}`;
}

/** The second line of a group: its band, how many events, and my answers
 *  to them in words, which its ring shows in colours. */
function groupLine(block: GroupBlock<EventListItem>): string {
    const counts = answerCounts(ringArcs(block.all));
    return [
        aggregated ? block.all[0].fanfare_name : '',
        m.eventGroups_count({ count: block.all.length }),
        block.all.some((event) => !block.events.includes(event)) ? span(block.all) : '',
        counts.PRESENT > 0
            ? m.eventGroups_present({ count: counts.PRESENT })
            : '',
        counts.MAYBE > 0 ? m.eventGroups_maybe({ count: counts.MAYBE }) : '',
        counts.ABSENT > 0 ? m.eventGroups_absent({ count: counts.ABSENT }) : '',
        counts.ask > 0 ? m.eventGroups_waiting({ count: counts.ask }) : '',
    ]
        .filter(Boolean)
        .join(' · ');
}
/** The row the agenda opens on: the first event not over. */
const openingId = $derived(sides.below[0]?.id ?? null);

// The agenda opens with the events ahead: those over follow when they come,
// and the rows on screen stay put meanwhile.
const loading = $derived(upcoming.isPending);
const failed = $derived(upcoming.isError && !upcoming.data);
const empty = $derived(
    !loading &&
        !failed &&
        !!ended.data &&
        sides.above.length === 0 &&
        sides.below.length === 0 &&
        !ended.hasNextPage &&
        !upcoming.hasNextPage,
);

/** Load the next page of a side, unless one is on its way. A page that
 *  failed is not asked again in a loop: its retry line asks. */
function more(side: typeof ended) {
    // On the way back to today, a page would land after the jump.
    if (agenda.returning) return;
    // Not while any page loads: a refetch of every page ends the same way.
    if (!side.hasNextPage || side.isFetching) return;
    if (side.isFetchNextPageError) return;
    // The detail beside the list shares the pages: one asking while the
    // other loads must not cancel its request.
    void side.fetchNextPage({ cancelRefetch: false });
}

let listEl: HTMLElement | undefined = $state();
revealWhenLoaded(
    () => listEl,
    () => loading,
);

// Beside the detail, the list scrolls in its pane. Below that width, the
// page does.
const onePane = new MediaQuery(ONE_PANE);
const scroller = $derived(onePane.current ? null : (pane ?? null));

// Beside the detail, the event it shows has its row in sight: a group folded
// by hand unfolds when one of its events opens. It unfolds once per event,
// so it can be folded again while that event stays open.
let unfoldedFor: string | null = null;
$effect(() => {
    if (onePane.current || !currentEventId || currentEventId === unfoldedFor) {
        return;
    }
    const event = [...sides.above, ...sides.below].find(
        (item) => item.id === currentEventId,
    );
    if (!event) return;
    unfoldedFor = currentEventId;
    if (event.group && folds.get(event.group.id) === false) {
        // No slide: the list scrolls to the row, and must measure it in place.
        slidingGroup = null;
        folds.set(event.group.id, true);
    }
});

// The group folded or unfolded by a tap on its ring: only that one slides.
// The others open or close at once, as the list comes back or follows the
// detail.
let slidingGroup: string | null = null;

/** Fold or unfold a group from its ring. */
function toggleGroup(id: string, open: boolean) {
    slidingGroup = id;
    folds.set(id, !open);
}

/** How long the events of a group take to slide in or out. */
function slideMs(id: string): number {
    return id === slidingGroup ? foldDuration() : 0;
}

/** What stays stuck at the top of the rows: the month heading, and above it
 *  the app bar when the page scrolls. Read off the heading itself. In the
 *  pane, the heading sticks inside the pane's padding, which its negative
 *  offset takes back. */
function stickyTop(): number {
    const heading = listEl?.querySelector<HTMLElement>('[data-month-head]');
    if (!heading) return 0;
    const padding = scroller
        ? parseFloat(getComputedStyle(scroller).paddingTop)
        : 0;
    return (
        padding +
        parseFloat(getComputedStyle(heading).top) +
        heading.offsetHeight
    );
}
const agenda = new AgendaScroll(() => scroller, stickyTop);
// The bar over the agenda stays flat while it shows today, as it opens.
$effect(() => setHeaderRest(() => agenda.standsOnToday()));

// Older events load near the top. After the first few, they load a screen
// ahead, so the reader rarely waits for them.
let topNear = $state(false);
let bottomNear = $state(false);
const endedPages = $derived(ended.data?.pages.length ?? 0);
const topMargin = $derived(
    endedPages > 1 ? '100% 0px 0px 0px' : '0px 0px 0px 0px',
);
$effect(() => {
    if (topNear) more(ended);
});
$effect(() => {
    if (bottomNear) more(upcoming);
});

// Rows that come in above keep the rows on screen where they are. The
// browser's own anchoring is off on the list, so the two do not add up.
let restore: (() => void) | null = null;
$effect.pre(() => {
    void sides.above;
    untrack(() => {
        restore = listEl ? agenda.holdPlace(listEl) : null;
    });
});
$effect(() => {
    void sides.above;
    untrack(() => {
        restore?.();
        restore = null;
    });
});
// Rows that come in below take the place of the room left under the list.
$effect(() => {
    void sides.below;
    untrack(() => agenda.trimRoom(listEl));
});

// --- Opening on today: on the first load, for other filters, and when the
// list comes back on screen from elsewhere. The back button puts it back
// where it was instead, once it has opened. ---
let todayAsked = $state(1);
let todayDone = 0;
// Asked and on its way: the effect may run again before the tick.
let todayPending = 0;
let opened = $state(false);
// A new event to reach opens the agenda on it, as when it first opened.
$effect.pre(() => {
    if (through) untrack(() => (opened = false));
});
// Compared as text: the same filters in new arrays are the same agenda.
const keys = $derived(
    JSON.stringify([endedSource.queryKey, upcomingSource.queryKey]),
);
$effect(() => {
    void keys;
    untrack(() => todayAsked++);
});
$effect(() => {
    const asked = todayAsked;
    // The rows of the old filters may show while the new ones load: today is
    // found among the new ones.
    if (
        asked === todayDone ||
        asked === todayPending ||
        loading ||
        refreshing ||
        failed
    )
        return;
    // Opened on an event, the list waits for the events over too: the
    // event may be one of them.
    if (!opened && currentEventId && ended.isPending) return;
    todayPending = asked;
    tick().then(() => {
        todayPending = 0;
        // Off screen, under a detail: it opens when it comes back.
        if (!listEl?.getClientRects().length) return;
        const current =
            !opened &&
            currentEventId &&
            listEl.querySelector(`[id="event-list-${currentEventId}"]`);
        if (current) agenda.openWith(listEl, current);
        else toToday();
        todayDone = asked;
        opened = true;
    });
});

let shownBefore = false;
/** How far the page was scrolled when an event or a group took the
 *  agenda's place, on a single pane: back from it, the agenda shows as it
 *  was left. Null while the agenda shows, or when it never showed, as for a
 *  detail opened from a link: back from it, the agenda opens on the event. */
let leftAt: number | null = null;
beforeNavigate(({ to }) => {
    shownBefore = !!listEl?.getClientRects().length;
    if (shownBefore && onePane.current && to && !isAgenda(to.url)) {
        leftAt = window.scrollY;
    }
});
afterNavigate(({ type, from, to }) => {
    if (type === 'enter' || !to || !isAgenda(to.url)) return;
    // Beside the detail, the list never left the screen.
    if (shownBefore) return;
    const left = from?.params?.eventId ?? null;
    const leftGroup = from?.params?.groupId ?? null;
    if (left || leftGroup) {
        void tick().then(() =>
            requestAnimationFrame(() => flashLeft(left, leftGroup)),
        );
    }
    if (leftAt !== null && onePane.current) {
        const top = leftAt;
        leftAt = null;
        // After the navigation's own scroll to the top of the page.
        void tick().then(() => window.scrollTo({ top, behavior: 'instant' }));
        return;
    }
    if (type === 'popstate' && opened) return;
    todayAsked++;
});

/** Light up for a moment the row just left, back from its page, so the eye
 *  finds it: the event's row, or its group's, folded over it. */
function flashLeft(eventId: string | null, groupId: string | null) {
    let row = eventId
        ? listEl?.querySelector<HTMLElement>(`[id="event-list-${eventId}"]`)
        : null;
    const group =
        groupId ??
        [...sides.above, ...sides.below].find((event) => event.id === eventId)
            ?.group?.id;
    if (!row && group) {
        row = listEl?.querySelector<HTMLElement>(`li[data-group="${group}"]`);
    }
    if (!row) return;
    row.removeAttribute('data-flash');
    // Restart the animation when it still runs.
    void row.offsetWidth;
    row.setAttribute('data-flash', '');
    row.addEventListener('animationend', () => row.removeAttribute('data-flash'), {
        once: true,
    });
}

/** Whether the address is the agenda's, rather than one of its pages. */
function isAgenda(url: URL): boolean {
    return /\/events\/?$/.test(url.pathname);
}

/** Scroll to today. */
function toToday() {
    void agenda.toToday(listEl);
}

/** Back to today, and to the agenda as it opens. */
function backToToday() {
    if (!through) {
        return agenda.backToToday(listEl, [
            endedSource.queryKey,
            upcomingSource.queryKey,
        ]);
    }
    // The agenda opened on an event: it goes back to the lists it opens
    // with on today.
    const today = { statuses: filterStatuses, typeIds: filterTypeIds };
    return agenda.backToToday(
        listEl,
        [
            eventListSource(scope, { filter: 'ended', ...today }).queryKey,
            eventListSource(scope, { filter: 'upcoming', ...today }).queryKey,
        ],
        () => {
            through = null;
        },
    );
}

// The Agenda tab, tapped while the agenda shows.
$effect(() => {
    const back = () => void backToToday();
    window.addEventListener(AGENDA_TODAY, back);
    return () => window.removeEventListener(AGENDA_TODAY, back);
});

// Optimistically patch my_status of one event in every cached list, so the
// attendance button updates instantly (and rolls back if the PUT fails).
function setItemStatus(eventId: string, status: string | null) {
    showAnswerInEventLists(eventId, status);
}

// A conflict stops being a real clash once I'm marked absent to the other
// event, so a row is only emphasized while at least one conflict remains active.
// Hidden clashes emphasize nothing.
function hasActiveConflict(event: EventListItem): boolean {
    return (
        showConflicts && event.conflicts.some((c) => c.my_status !== 'ABSENT')
    );
}

/** The row's second line: when, what kind, which band, where. */
function detailLine(event: EventListItem): string {
    return [
        listTime(event),
        shownType(event),
        aggregated ? event.fanfare_name : '',
        event.location,
    ]
        .filter(Boolean)
        .join(' · ');
}

/** When a clash takes place. On the day of a row that takes one day, its time
 *  or "All day" is enough. Otherwise it needs its day too: an overlap can
 *  start the day before, or fall on one day of a row that takes several. */
function clashTime(conflict: ConflictItem, event: EventListItem): string {
    const day = (iso: string, allDay: boolean) =>
        formatEventDay(iso, allDay, { dateStyle: 'short' });
    const rowTakesDays =
        event.all_day &&
        !!event.end_date &&
        day(event.end_date, true) !== day(event.start_date, true);
    const sameDay =
        !rowTakesDays &&
        day(conflict.start_date, conflict.all_day) ===
            day(event.start_date, event.all_day);
    if (sameDay) return listTime(conflict);
    return conflict.all_day
        ? formatEventWhen(conflict)
        : formatDate(conflict.start_date);
}

/** My answer to another band's event, null when I have not given one. */
function answer(status: string | null): string | null {
    return status && status !== 'NOT_ANSWERED' ? status : null;
}
</script>

<!-- Rows shaped like the events, so nothing moves when they come: the day, the
     name and its second line, and the answer. Each bar sits in a box the
     height of the line it stands for. Only the events ahead have a button. -->
{#snippet rowsLoading(count: number, ahead: boolean)}
	<ul class="space-y-0.5">
		{#each { length: count } as _}
			<li class="flex items-center gap-1 rounded-lg border-2 border-transparent animate-pulse motion-reduce:animate-none">
				<span class="flex min-w-0 flex-1 items-center gap-1 py-2">
					<span class="flex w-12 shrink-0 flex-col items-center">
						<span class="flex h-4 items-center"><span class="block h-3 w-7 rounded bg-surface-200-800"></span></span>
						<span class="flex h-7 items-center"><span class="block h-5 w-6 rounded bg-surface-200-800"></span></span>
					</span>
					<span class="min-w-0 flex-1 px-1">
						<span class="flex h-6 items-center"><span class="block h-4 w-3/5 rounded bg-surface-200-800"></span></span>
						<span class="flex h-5 items-center"><span class="block h-3.5 w-2/5 rounded bg-surface-200-800"></span></span>
					</span>
				</span>
				<span class="flex min-w-14 shrink-0 justify-center pr-2">
					{#if ahead}
						<span class="size-12 rounded-full bg-surface-200-800"></span>
					{/if}
				</span>
			</li>
		{/each}
	</ul>
{/snippet}

<!-- An event's row. In a clash group, `clash` holds the ids of its events:
     the group shows the day and the clash, so the row shows neither, and
     keeps a box only for a clash with an event outside the group. -->
{#snippet eventRow(event: EventListItem, clash: Set<string> | null, inGroup = false)}
	{@const myStatus = event.my_status}
	{@const day = listDay(event)}
	{@const status = listedStatus(event)}
	{@const off = status === 'CANCELLED' || status === 'DELETED'}
	{@const asks = !off && status !== 'DRAFT'}
	{@const boxes = !showConflicts ? [] : clash ? event.conflicts.filter((conflict) => !clash.has(conflict.event_id)) : event.conflicts}
	<li
		id="event-list-{event.id}"
		data-agenda-row
		{@attach (el) => (!clash && !inGroup && event.id === openingId ? agenda.opening(el) : undefined)}
		class="relative rounded-lg border-2 transition-colors {currentEventId === event.id ? 'bg-primary-500/10 border-primary-500/30' : !clash && hasActiveConflict(event) && !myStatus ? 'bg-warning-500/10 border-transparent' : 'border-transparent hover:not-has-[.button-press:hover]:bg-surface-100-900'}"
	>
		<div class="flex items-center gap-1">
			<a
				href={aggregated
						? `/fanfare/all/events/${event.id}?f=${event.fanfare_slug}`
						: `/fanfare/${fanfareSlug}/events/${event.id}`}
				aria-current={currentEventId === event.id ? 'page' : undefined}
				use:morphToDetail
				class="flex min-w-0 flex-1 items-center gap-1 py-2 rounded-lg row-press"
			>
				<!-- The day leads the row, as in a diary: the eye runs down
				     the column of days. In a clash, the group shows it once,
				     and the link only says it to a screen reader. -->
				{#if clash}
					<time datetime={event.start_date} class="sr-only">{day.weekday} {day.day}</time>
				{:else}
					<time datetime={event.start_date} class="flex w-12 shrink-0 flex-col items-center leading-tight">
						<span class="text-xs font-semibold text-surface-600-400">{day.weekday}</span>
						<span class="{day.day.length > 2 ? 'text-base' : 'text-xl'} font-semibold">{day.day}</span>
					</time>
				{/if}
				<div class="min-w-0 flex-1 px-1">
					<!-- Two lines rather than an ellipsis: the tags come after
					     the name and must not leave it a few letters. -->
					<!-- In an open group, a step below the group's name, which heads
					     them. -->
					<p class="line-clamp-2 font-medium {inGroup ? 'text-[0.9375rem]' : ''} {off ? 'text-surface-600-400' : ''}">
						{eventLabel(event)}
						<EventStatusTag {status} />
						<!-- Going on: started before today, it shows below the mark. -->
						{#if isUnderway(event) && status !== 'DELETED'}
							<OngoingChip />
						{/if}
					</p>
					{#if clash}
						<!-- The band's logo tells whose event it is. -->
						<p class="flex items-center gap-1.5 text-sm text-surface-600-400">
							<BandAvatar logo={event.fanfare_logo ?? null} name={event.fanfare_name ?? ''} size={20} />
							<span class="truncate">{detailLine(event)}</span>
						</p>
					{:else}
						<p class="truncate text-sm text-surface-600-400">{detailLine(event)}</p>
					{/if}
				</div>
			</a>
			<!-- Nothing to answer on a cancelled or deleted event, nor on a draft. Once the event is
			     over, the answer is shown, no longer asked. -->
			<div class="relative z-10 flex min-w-14 shrink-0 justify-center pr-2 text-sm">
				{#if !asks}
					<!-- Keeps the column, so the rows stay aligned. -->
				{:else if isOver(event)}
					<AttendanceAnswer status={myStatus} instrumentKind={event.my_alternate_instrument_kind} />
				{:else}
					<!-- Not while the rows of old filters show: an answer given
					     there would not show until the new rows come. -->
					<span class="contents" inert={refreshing}>
						<AttendanceCycleButton
							currentStatus={myStatus}
							fanfareSlug={aggregated ? (event.fanfare_slug ?? '') : fanfareSlug}
							eventId={event.id}
							alternateKind={event.my_alternate_instrument_kind}
							onStatusChange={(status) => setItemStatus(event.id, status)}
						/>
					</span>
				{/if}
			</div>
		</div>
		<!-- A clash with an event not beside this one, on two lines. First
		     what kind of clash, with an icon and a word so the colour is not
		     the only cue, whether the other event is confirmed, and my answer
		     to it. Then which event, when, and in which band. Its band's logo
		     sits in the column of days, inside the box: it belongs to the
		     clash. The box keeps the same margin on three sides of the row, so
		     it does not touch the row's tint; its first column is narrower by
		     as much, which keeps the logo under the day. -->
		{#if boxes.length > 0}
			<div class="relative z-10 flex flex-col gap-1 px-2 pb-2">
				{#each boxes as conflict (conflict.event_id)}
					{@const overlap = conflict.type === 'overlap'}
					<a
						href="/fanfare/{conflict.fanfare_slug}/events/{conflict.event_id}"
						data-conflict={conflict.type}
						class="grid grid-cols-[2rem_minmax(0,1fr)] items-center gap-x-1 rounded-lg py-1.5 pr-2 text-xs transition-colors {overlap ? 'bg-error-500/10 hover:bg-error-500/15 active:bg-error-500/20' : 'bg-warning-500/10 hover:bg-warning-500/15 active:bg-warning-500/20'}"
					>
						<span class="flex justify-center">
							<BandAvatar logo={conflict.fanfare_logo} name={conflict.fanfare_name} size={28} />
						</span>
						<span class="flex min-w-0 flex-col gap-0.5 pl-1">
							<span class="flex flex-wrap items-center gap-x-1.5 gap-y-0.5 font-semibold {overlap ? 'text-error-700-300' : 'text-warning-700-300'}">
								{#if overlap}
									<Clock size={14} strokeWidth={2.5} aria-hidden="true" />
								{:else}
									<CalendarDays size={14} strokeWidth={2.5} aria-hidden="true" />
								{/if}
								<span class="whitespace-nowrap">{overlap ? m.events_conflictOverlap() : m.events_conflictSameDay()}</span>
								<EventStatusTag status={conflict.confirmation_status} />
								<!-- On a line of its own when the row is too narrow, still on the right. -->
								<span class="ml-auto">
									<AttendanceAnswer status={answer(conflict.my_status)} marked={false} />
								</span>
							</span>
							<span class="truncate text-surface-700-300">{[eventRefLabel(conflict), clashTime(conflict, event), conflict.fanfare_name].join(' · ')}</span>
						</span>
					</a>
				{/each}
			</div>
		{/if}
	</li>
{/snippet}

<!-- One list from the past to the future. The events over are above the Today
     mark, the others below it, and it opens just under the mark. -->
<div bind:this={listEl} data-agenda-list data-agenda-fade={agenda.fade} aria-busy={refreshing || undefined} class="[overflow-anchor:none]" {@attach agenda.followScroll}>
	{#if refreshing}
		<!-- Where the month headings stick, with no height of its own: the rows
		     do not move as it comes and goes. -->
		<div class="sticky z-30 h-0 top-[calc(var(--header-height)-1px)] expanded:-top-3">
			<div class="absolute inset-x-0 top-0"><LinearProgress /></div>
		</div>
	{/if}
	{#if loading}
		<!-- The month heading of the first rows. Loaded, the agenda scrolls to
		     them, and the heading sticks to the top of the list, above its
		     top padding: the skeleton moves up by as much. An offset, not a
		     negative margin: a margin would move the list too. -->
		<div class="skeleton-delayed relative -top-3" aria-hidden="true">
			<div class="flex h-8 items-center animate-pulse motion-reduce:animate-none">
				<span class="block h-3.5 w-24 rounded bg-surface-200-800"></span>
			</div>
			{@render rowsLoading(6, true)}
		</div>
	{:else if failed}
		<LoadFailure retry={() => upcoming.refetch()} compact />
	{:else if empty}
		<NoEvents side="all" statuses={filterStatuses} typeIds={filterTypeIds} {board} {onResetFilters} />
	{:else}
		<!-- The top of the rows loaded. The floating Today button shows when
		     the reader reaches it, as they can go no further for now. -->
		<div {@attach agenda.end} aria-hidden="true"></div>
		<!-- The top: older events to load, else the start of the agenda. -->
		{#if ended.isPending}
			<div class="skeleton-delayed" aria-hidden="true">{@render rowsLoading(2, false)}</div>
		{:else if ended.isError && !ended.data}
			<LoadFailure retry={() => ended.refetch()} compact />
		{:else if ended.isFetchNextPageError}
			<LoadFailure retry={() => ended.fetchNextPage()} compact />
		{:else if ended.hasNextPage}
			<!-- For the keyboard, which does not scroll to load them. It shows
			     only with the focus. -->
			<button type="button" class="btn btn-sm preset-tonal sr-only focus:not-sr-only focus:mb-2 focus:w-full" onclick={() => more(ended)}>
				{m.events_loadOlder()}
			</button>
			<div {@attach agenda.near((near) => (topNear = near), topMargin)} aria-hidden="true"></div>
			{#if ended.isFetchingNextPage}
				<div class="skeleton-delayed" aria-hidden="true">{@render rowsLoading(2, false)}</div>
			{/if}
		{:else if sides.above.length > 0}
			<!-- The start of the agenda: nothing before it. -->
			<div data-agenda-end="start" aria-hidden="true"></div>
		{:else}
			<NoEvents side="ended" statuses={filterStatuses} typeIds={filterTypeIds} {board} />
		{/if}

		{#each shownMonths as group, index (group.key)}
			<!-- 1px under the header: --header-height is a rounded clientHeight,
			     and with a fractional device pixel ratio the header ends a
			     fraction lower, a gap the list scrolled through. The header is
			     painted above (z-30) and hides the overlap. The month is a
			     section title, larger and darker than the weekday of the
			     rows, with room above it. -->
			<div data-month-head class="sticky z-20 py-1 top-[calc(var(--header-height)-1px)] expanded:-top-3 bg-surface-50-950 first-letter:uppercase {index > 0 ? 'mt-3' : ''}">
				<span class="text-sm font-semibold text-surface-950-50">{group.label}</span>
			</div>
			<ul class="space-y-0.5" role="list">
				{#each group.entries as entry (entry.kind === 'event' ? entry.event.id : entry.key)}
					{#if entry.kind === 'today'}
						<li data-agenda-row data-today-mark>
							<TodayMark day={entry.day} onclick={backToToday} />
						</li>
						{#if sides.below.length === 0 && !upcoming.hasNextPage}
							<li data-agenda-row {@attach agenda.opening}>
								<NoEvents side="upcoming" statuses={filterStatuses} typeIds={filterTypeIds} {board} {onResetFilters} />
							</li>
						{/if}
					{:else if entry.kind === 'clash'}
						{@const state = clashState(entry.events)}
						{@const overlap = entry.type === 'overlap'}
						{@const bands = clashBands(entry.events)}
						{@const day = listDay(entry.events[0])}
						{@const ids = new Set(entry.events.map((member) => member.id))}
						<!-- A clash between events of the list, shown once: what kind of
						     clash, then its events under one day. Tinted while an answer
						     is missing, neutral once settled. The agenda opens on the
						     whole group, not on its first row, so its heading shows:
						     a group never crosses the Today mark, so the first event
						     ahead is the first of its group. -->
						<li
							data-clash={entry.type}
							{@attach (el) => (openingId && ids.has(openingId) ? agenda.opening(el) : undefined)}
							class="rounded-xl border {state.settled ? 'border-surface-200 dark:border-surface-700' : overlap ? 'border-error-500/35' : 'border-warning-500/40'} {!state.settled && state.unanswered ? (overlap ? 'bg-error-500/5' : 'bg-warning-500/10') : ''}"
						>
							<p class="flex flex-wrap items-center gap-x-1.5 px-3 pt-2 text-xs font-semibold {state.settled ? (state.playsWith ? 'text-success-700-300' : 'text-surface-600-400') : overlap ? 'text-error-700-300' : 'text-warning-700-300'}">
								{#if state.settled && state.playsWith}
									<Check size={14} strokeWidth={2.5} aria-hidden="true" />
								{:else if overlap}
									<Clock size={14} strokeWidth={2.5} aria-hidden="true" />
								{:else}
									<CalendarDays size={14} strokeWidth={2.5} aria-hidden="true" />
								{/if}
								<span>
									{overlap ? m.events_conflictOverlap() : m.events_conflictSameDay()}{#if bands > 2}{' · '}{m.events_clashBands({ count: bands })}{/if}{#if state.settled && state.playsWith}{' · '}{m.events_clashPlaysWith({ band: state.playsWith.fanfare_name ?? '' })}{/if}
								</span>
							</p>
							<div class="flex">
								<time datetime={entry.events[0].start_date} class="flex w-12 shrink-0 flex-col items-center pt-3 leading-tight">
									<span class="text-xs font-semibold text-surface-600-400">{day.weekday}</span>
									<span class="{day.day.length > 2 ? 'text-base' : 'text-xl'} font-semibold">{day.day}</span>
								</time>
								<ul class="min-w-0 flex-1" role="list">
									{#each entry.events as member (member.id)}
										{@render eventRow(member, ids)}
									{/each}
								</ul>
							</div>
						</li>
					{:else if entry.kind === 'group'}
						{@const open = groupOpen(entry)}
						{@const ids = new Set(entry.events.map((member) => member.id))}
						{@const day = listDay(entry.events[0])}
						<!-- The events of a festival, a weekend or a tour, under one
						     heading that folds them. The agenda opens on the whole
						     block, so its heading shows. -->
						<li
							data-group={entry.group.id}
							{@attach (el) => (openingId && ids.has(openingId) ? agenda.opening(el) : undefined)}
							class="relative isolate rounded-xl outline -outline-offset-1 transition-colors duration-200 motion-reduce:transition-none {open ? 'outline-surface-200 dark:outline-surface-700' : 'outline-transparent'}"
						>
							<!-- Unfolded, a thin line goes round the heading and its events.
							     There is no background, so a selected, hovered or clashing row
							     keeps its colour. The line is an outline, so folding moves nothing.
							     The block isolates its rows, so the line is drawn over their
							     backgrounds and not hidden by a hovered or selected row. It is
							     one step lighter in the dark theme, to stand out as much as in
							     the light one. Folded, the group is one row, plain like an event's.
							     The heading leads to the group's page; the ring, my answers to
							     its events, folds and unfolds them, as the disc of an event
							     answers it. The transparent border lines the ring up with the
							     discs of the rows below. -->
							<div class="relative flex items-center gap-1 rounded-xl border-2 transition-colors {currentGroupId === entry.group.id ? 'bg-primary-500/10 border-primary-500/30' : 'border-transparent hover:not-has-[.button-press:hover]:bg-surface-100-900'}">
								<a
									href={groupHref(entry)}
									aria-current={currentGroupId === entry.group.id ? 'page' : undefined}
									class="flex min-w-0 flex-1 items-center gap-1 rounded-lg py-2 row-press"
								>
									<time datetime={entry.events[0].start_date} class="flex w-12 shrink-0 flex-col items-center leading-tight">
										<span class="text-xs font-semibold text-surface-600-400">{day.weekday}</span>
										<span class="{day.day.length > 2 ? 'text-base' : 'text-xl'} font-semibold">{day.day}</span>
									</time>
									<span class="min-w-0 flex-1 px-1">
										<span class="block line-clamp-2 font-semibold">{entry.continued ? m.eventGroups_continued({ name: entry.group.name }) : entry.group.name}</span>
										<span class="block truncate text-sm text-surface-600-400">{groupLine(entry)}</span>
									</span>
								</a>
								<div class="relative z-10 flex min-w-14 shrink-0 justify-center pr-2">
									<button
										type="button"
										aria-expanded={open}
										aria-controls={entry.key}
										aria-label={open ? m.eventGroups_fold({ name: entry.group.name }) : m.eventGroups_unfold({ name: entry.group.name })}
										onclick={() => toggleGroup(entry.group.id, open)}
										class="relative grid size-12 shrink-0 place-items-center rounded-full button-press"
									>
										<AnswerRing arcs={ringArcs(entry.all)} {open} />
									</button>
								</div>
							</div>
							{#if open}
								<ul
									id={entry.key}
									class="*:last:rounded-b-xl"
									role="list"
									aria-label={entry.group.name}
									transition:slide={{ duration: slideMs(entry.group.id), easing: quintOut }}
								>
									{#each entry.events as member (member.id)}
										{@render eventRow(member, null, true)}
									{/each}
								</ul>
							{/if}
						</li>
					{:else}
						{@render eventRow(entry.event, null)}
					{/if}
				{/each}
			</ul>
		{/each}

		<!-- The bottom: later events to load, else the end of the agenda. -->
		{#if upcoming.isFetchNextPageError}
			<LoadFailure retry={() => upcoming.fetchNextPage()} compact />
		{:else if upcoming.hasNextPage}
			<div {@attach agenda.near((near) => (bottomNear = near), '200px')} aria-hidden="true"></div>
			{#if upcoming.isFetchingNextPage}
				<div class="skeleton-delayed" aria-hidden="true">{@render rowsLoading(2, true)}</div>
			{/if}
		{:else if sides.below.length > 0}
			<div data-agenda-end="end" aria-hidden="true"></div>
		{/if}

		<!-- The bottom of the rows loaded. -->
		<div {@attach agenda.end} aria-hidden="true"></div>
		<div data-agenda-room style:height="{agenda.room}px" aria-hidden="true"></div>
	{/if}

	<!-- Room for the FAB and the floating Today button, which float on one
	     line, so they hide no row and no message. The page leaves room only
	     for the nav bar. The button comes last, so it can stay on its line
	     down to the end of the list. -->
	<div class="h-(--fab-room-over-nav)" aria-hidden="true"></div>
	{#if opened}
		<TodayChip shown={agenda.showsTodayButton} direction={agenda.openingAbove ? 'up' : 'down'} onclick={backToToday} />
	{/if}
</div>

<style>
	/* The row just left, lit for a moment (see flashLeft). An inset shadow
	   paints over the row's background and under its content, so nothing
	   moves. The attribute comes from a script: global, or Svelte would drop
	   the rule as unused. */
	:global(li[data-flash]) {
		animation: agenda-left-flash 1.6s ease-out;
	}
	@keyframes -global-agenda-left-flash {
		from {
			box-shadow: inset 0 0 0 100vmax color-mix(in oklch, var(--color-primary-500) 25%, transparent);
		}
		to {
			box-shadow: inset 0 0 0 100vmax transparent;
		}
	}
</style>
