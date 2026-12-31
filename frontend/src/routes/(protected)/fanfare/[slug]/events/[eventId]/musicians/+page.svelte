<script lang="ts">
import { EllipsisVertical, UserPlus, UtensilsCrossed } from '@lucide/svelte';
import {
    createMutation,
    createQuery,
    MutationObserver,
    useMutationState,
    useQueryClient,
} from '@tanstack/svelte-query';
import { untrack } from 'svelte';
import { attendanceLabel, playsAt } from '#lib/attendance.ts';
import { clickedButton } from '#lib/clicked-button.ts';
import AnswerCounts from '#lib/components/AnswerCounts.svelte';
import AnswerDisc from '#lib/components/AnswerDisc.svelte';
import AttendanceCycleButton from '#lib/components/AttendanceCycleButton.svelte';
import GuestPicker from '#lib/components/GuestPicker.svelte';
import InstrumentDisc from '#lib/components/InstrumentDisc.svelte';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import InstrumentSheet from '#lib/components/InstrumentSheet.svelte';
import Markdown from '#lib/components/Markdown.svelte';
import MemberBadge from '#lib/components/MemberBadge.svelte';
import MemberZone from '#lib/components/MemberZone.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PendingSpinner from '#lib/components/PendingSpinner.svelte';
import PickerSheet from '#lib/components/PickerSheet.svelte';
import SectionDisc from '#lib/components/SectionDisc.svelte';
import SectionSummary from '#lib/components/SectionSummary.svelte';
import SegmentedChoice from '#lib/components/SegmentedChoice.svelte';
import { leaveWhenGone } from '#lib/detail-query.svelte.ts';
import { writeErrorMessage } from '#lib/errors.ts';
import {
    type AttendanceItem,
    answerGroups,
    answerTotals,
    dietGroups,
    type Playability,
    type SectionCount,
    sectionGroups,
    sectionKey,
    summarySections,
} from '#lib/event-musicians.ts';
import {
    askedView,
    type MusiciansView,
    musiciansView,
} from '#lib/event-musicians-view.svelte.ts';
import { eventShortDay, isOver } from '#lib/eventDates.ts';
import { groupedLabel } from '#lib/eventTypes.ts';
import { showAnswer, showAnswerInEventLists } from '#lib/feed-answers.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { dietIcon, dietLabel, tallyDiets } from '#lib/logistics.ts';
import {
    ANSWER_KEY,
    type AnyWrite,
    type BoardAnswer,
    boardAttendanceOptions,
    boardQuickAttendanceOptions,
    latestWrite,
    NoAnswerError,
    retryDetail,
    servedStatus,
    shownAnswerStands,
    storedAnswer,
} from '#lib/mutations/attendance.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import type { InstrumentOption } from '#lib/pieces.ts';
import { PLAYABILITY_LABELS } from '#lib/playability.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { apiQuery, qk } from '#lib/query.ts';
import { toaster } from '#lib/toast.ts';
import { afterNavigate } from '$app/navigation';
import { page } from '$app/state';

interface Props {
    data: {
        fanfare: { slug: string; name: string };
        musician: {
            id: string;
            is_board: boolean;
            primary_instrument_id: string | null;
        };
        instruments: InstrumentOption[];
        // biome-ignore lint/suspicious/noExplicitAny: raw event detail payload
        detail: any;
    };
    /** Rendered beside the list as a swipe preview of another event. */
    preview?: boolean;
    /** A swipe has committed to this preview: declare the header now, so the
     *  header does not wait on the navigation behind it. */
    committed?: boolean;
}

const { data, preview = false, committed = false }: Props = $props();

const slug = $derived(data.fanfare.slug);
// Unique per mount: the swipe previews mount this page twice more.
const uid = $props.id();
// From the data, not the URL: a preview shows another event than the URL's.
const eventId = $derived(data.detail.event.id as string);
const isBoard = $derived(data.musician.is_board);

// The event page's own detail: an answer given there, or here, refreshes both.
const query = createQuery(() => ({
    queryKey: qk.event(slug, eventId),
    // biome-ignore lint/suspicious/noExplicitAny: raw event detail payload
    queryFn: (): Promise<any> =>
        apiQuery(`/api/fanfare/${slug}/events/${eventId}`),
    initialData: data.detail,
}));

leaveWhenGone(query, () => ({
    href: `/fanfare/${slug}/events`,
    queryKey: qk.event(slug, eventId),
    enabled: !preview,
}));

const detail = $derived(query.data);
const event = $derived(detail.event);
const attendances: AttendanceItem[] = $derived(detail.attendances ?? []);
const playability: Playability | null = $derived(detail.playability ?? null);
// Board members and this event's organizers: they count the meals.
const canEdit: boolean = $derived(detail.can_edit ?? false);
const eventHref = $derived(`/fanfare/${slug}/events/${eventId}`);

// The roster says which instrument each musician usually plays, so a musician
// moved to another section for this event shows it, and which guests the
// board can bring in.
const roster = createQuery(() => musiciansOptions(slug));
const usualInstrument = $derived(
    new Map(
        (roster.data ?? []).map((mu) => [
            mu.id,
            mu.primary_instrument?.id ?? null,
        ]),
    ),
);

type View = MusiciansView;

// Opened on a view or a section from the event: the meals from its total,
// a section from the board's summary. A swipe carries the view of the list
// it leaves. The previews share it, so they slide in on the same view.
// Whether this page is a preview never changes: read it once.
const isPreview = untrack(() => preview);
if (!isPreview)
    musiciansView.value = askedView(page.url.searchParams.get('view'));
// Back and forward reuse this page too: take the view of the address reached.
// The section asked for from the event page is brought into view here, and
// not on mount: SvelteKit scrolls back to the top after mounting the page,
// which would stop the scroll short.
afterNavigate((navigation) => {
    if (isPreview) return;
    musiciansView.value = askedView(page.url.searchParams.get('view'));
    if (navigation.type !== 'popstate') {
        pickedSection = page.url.searchParams.get('section');
    }
});
const view = $derived(musiciansView.value);
const shownView: View = $derived(
    view === 'meals' && !(canEdit && event.meal_provided) ? 'sections' : view,
);

const VIEWS = $derived([
    { value: 'sections' as View, label: m.eventDetail_viewSections() },
    { value: 'answers' as View, label: m.eventDetail_viewAnswers() },
    ...(canEdit && event.meal_provided
        ? [{ value: 'meals' as View, label: m.eventDetail_meals() }]
        : []),
]);

const totals = $derived(answerTotals(attendances));
const sections = $derived(
    sectionGroups(attendances, data.instruments, playability),
);
const byAnswer = $derived(answerGroups(attendances));
const byDiet = $derived(dietGroups(attendances));
const dietTallies = $derived(tallyDiets(attendances));
const sureMeals = $derived(dietTallies.reduce((n, t) => n + t.present, 0));
const maybeMeals = $derived(dietTallies.reduce((n, t) => n + t.maybe, 0));

// The sections as chips for the summary at the top of the sections view: the
// same chips as on the event page.
const sectionChips: SectionCount[] = $derived(
    summarySections(sections, playability),
);

/** The instrument a musician plays at this event only, when it is not the
 *  one they usually play. */
function playsHere(att: AttendanceItem): string | null {
    if (!playsAt(att.status) || !att.instrument_id) return null;
    if (!usualInstrument.has(att.musician_id)) return null;
    if (usualInstrument.get(att.musician_id) === att.instrument_id) return null;
    return instrumentKindLabel(att.instrument_kind);
}

// --- The section asked for from the event's summary -------------------------

/** Where each section starts in the list. */
const sectionElements: Record<string, HTMLElement> = $state({});
/** The section asked for, lit up for a moment. */
let pickedSection = $state<string | null>(null);

/** Where each answer's group starts in the list. */
const answerElements: Record<string, HTMLElement> = $state({});
/** The answer picked in the summary, lit up for a moment. */
let pickedAnswer = $state<string | null>(null);

/** Bring a group of the list into view. */
function scrollToGroup(element: HTMLElement | undefined) {
    const reduce = window.matchMedia(
        '(prefers-reduced-motion: reduce)',
    ).matches;
    element?.scrollIntoView({
        behavior: reduce ? 'auto' : 'smooth',
        block: 'start',
    });
}

/** Where each diet's group starts in the meals view. */
const dietElements: Record<string, HTMLElement> = $state({});
/** The diet picked in the summary, lit up for a moment. */
let pickedDiet = $state<string | null>(null);

$effect(() => {
    const diet = pickedDiet;
    if (!diet || shownView !== 'meals') return;
    scrollToGroup(dietElements[diet]);
    const timer = setTimeout(() => (pickedDiet = null), 1500);
    return () => clearTimeout(timer);
});

$effect(() => {
    const status = pickedAnswer;
    if (!status || shownView !== 'answers') return;
    scrollToGroup(answerElements[status]);
    const timer = setTimeout(() => (pickedAnswer = null), 1500);
    return () => clearTimeout(timer);
});

$effect(() => {
    const anchor = pickedSection;
    if (!anchor || shownView !== 'sections') return;
    scrollToGroup(sectionElements[anchor]);
    const timer = setTimeout(() => (pickedSection = null), 1500);
    return () => clearTimeout(timer);
});

// --- What the board does for a musician -------------------------------------

const queryClient = useQueryClient();

/** The key of the board's answers from the menu and the guest picker. */
const BOARD_ANSWER = ['board-answer'];

// The board's answers from the menu. They wait for the network rather than
// pausing offline. Each one stays pending until its event is read again, so
// a spinner hands over to the new instrument or the new guest with no gap.
// Taken when the answer is given: a swipe may show another event meanwhile.
const boardAnswer = createMutation(() => {
    // Taken now: the scope of all bands changes band on a swipe.
    const forEvent = eventId;
    const forBand = slug;
    return {
        ...boardAttendanceOptions(forBand, forEvent),
        // A key per event: after a swipe, the answer on its way keeps these
        // options instead of taking those of the event shown.
        mutationKey: [...BOARD_ANSWER, forEvent],
        retry: retryDetail,
        // An instrument goes with the musician's answer as it stands when its
        // turn comes: an answer the server refused meanwhile has gone back,
        // and must not be sent again.
        mutationFn: ({ musicianId, ...answer }: BoardAnswer) => {
            const instrument = answer.alternate_instrument_id !== undefined;
            const status = instrument
                ? storedAnswer(
                      (write) => isStatusWrite(write, forEvent, musicianId),
                      qk.event(forBand, forEvent),
                      (detail) => servedStatus(detail, musicianId),
                  )
                : answer.status;
            if (!status || (instrument && status === 'NOT_ANSWERED')) {
                return Promise.reject(new NoAnswerError());
            }
            return writeJson(
                'PUT',
                `/api/fanfare/${forBand}/events/${forEvent}/attendance/${musicianId}`,
                { ...answer, status },
            );
        },
        networkMode: 'always' as const,
        onSuccess: () =>
            queryClient.invalidateQueries({
                queryKey: qk.event(forBand, forEvent),
            }),
        onError: (err: Error) => {
            // The refusal of the answer already said why.
            if (err instanceof NoAnswerError) return;
            toaster.error({
                description: writeErrorMessage(err, m.matrix_updateError),
            });
        },
    };
});

/** A board's answer for a musician, as a write sends it. */
interface BoardWrite {
    eventId: string;
    musicianId: string;
    /** Whether it sets the instrument for the event. */
    instrument: boolean;
}

/** What a write sends, when it is the board's answer for a musician: from
 *  the menu, or from a round button. */
function boardWrite(write: AnyWrite): BoardWrite | null {
    const [kind, forEvent, musicianId] = (write.options.mutationKey ??
        []) as string[];
    if (kind === BOARD_ANSWER[0]) {
        // A write is in the cache a moment before it is sent.
        const answer = write.state.variables as BoardAnswer | undefined;
        if (!answer) return null;
        return {
            eventId: forEvent,
            musicianId: answer.musicianId,
            instrument: answer.alternate_instrument_id !== undefined,
        };
    }
    // Without a musician, it is the answer of the signed-in musician.
    if (kind === ANSWER_KEY[0]) {
        return {
            eventId: forEvent,
            musicianId: musicianId ?? data.musician.id,
            instrument: false,
        };
    }
    return null;
}

/** The board's writes and their states, to follow them as they change. */
const boardWrites = useMutationState({
    filters: { predicate: (write) => boardWrite(write) !== null },
    select: (write) => ({
        ...(boardWrite(write) as BoardWrite),
        status: write.state.status,
    }),
});
/** The board's answers on their way to this event. */
const answersHere = $derived(
    boardWrites.filter(
        (answer) => answer.eventId === eventId && answer.status === 'pending',
    ),
);

/** Whether a write is the board's answer to a musician, instrument aside. */
function isStatusWrite(
    write: AnyWrite,
    forEvent: string,
    musicianId: string,
): boolean {
    const answer = boardWrite(write);
    return (
        !!answer &&
        !answer.instrument &&
        answer.eventId === forEvent &&
        answer.musicianId === musicianId
    );
}

/** The latest answer the board gave a musician from this device. */
function latestBoardAnswer(forEvent: string, musicianId: string) {
    return latestWrite((write) => isStatusWrite(write, forEvent, musicianId));
}

/** Answers shown at once by the round buttons and the menu, until the
 *  refetched event has them. A refetch between two taps still holds the
 *  first answer: the second one stays shown until the server has it too. */
let shownAnswers = $state<Record<string, string | null>>({});
// Each answer shown stands as long as its latest write says so. Taps that
// come back to the server's answer keep it shown while the earlier ones land.
// An answer refused goes, and so does the one put back after it: that one may
// be an earlier tap, which the server never had either.
$effect.pre(() => {
    // The list is updated in place: read its items to follow them. A read of
    // the event may end an answer stored before it.
    void boardWrites.map((write) => write.status);
    void query.dataUpdatedAt;
    void query.fetchStatus;
    const served = new Map(attendances.map((a) => [a.musician_id, a.status]));
    const waiting = Object.entries(shownAnswers).filter(([id, status]) =>
        shownAnswerStands(
            latestBoardAnswer(eventId, id),
            status,
            served.get(id) ?? 'NOT_ANSWERED',
            qk.event(slug, eventId),
        ),
    );
    if (waiting.length !== Object.keys(shownAnswers).length) {
        shownAnswers = Object.fromEntries(waiting);
    }
});

/** Show a new answer to `forEvent` at once. My own also shows in the agenda
 *  and the feed, as when I answer on the event page. After a swipe, the list
 *  shows another event: the answer then only goes to the agenda and the
 *  feed. */
function showStatus(
    att: AttendanceItem,
    status: string | null,
    forEvent: string,
) {
    if (forEvent === eventId) {
        shownAnswers = { ...shownAnswers, [att.musician_id]: status };
    }
    if (att.musician_id !== data.musician.id) return;
    showAnswer(forEvent, status);
    showAnswerInEventLists(forEvent, status);
}

/** A musician's answer as the list shows it. */
function shownStatus(att: AttendanceItem): string | null {
    const status =
        att.musician_id in shownAnswers
            ? shownAnswers[att.musician_id]
            : att.status;
    return status && status !== 'NOT_ANSWERED' ? status : null;
}

/** The musician whose menu is open, and the button that opened it. */
let menuFor = $state<AttendanceItem | null>(null);
let menuOpen = $state(false);
let menuAnchor: HTMLElement | null = null;
let instrumentFor = $state<AttendanceItem | null>(null);
let instrumentOpen = $state(false);

const CLEAR = 'clear';
const INSTRUMENT = 'instrument';

interface MenuEntry {
    id: string;
    label: string;
    detail?: string;
}

const menuGroups = $derived.by(() => {
    const att = menuFor;
    if (!att) return [];
    const status = shownStatus(att);
    const groups: { items: MenuEntry[] }[] = [
        {
            items: ['PRESENT', 'MAYBE', 'ABSENT'].map((value) => ({
                id: value,
                label: attendanceLabel(value),
            })),
        },
    ];
    if (status) {
        groups.push({ items: [{ id: CLEAR, label: m.events_clearAnswer() }] });
    }
    // The roster says which instrument is the usual one: until it is there,
    // the usual one could be stored as an exception.
    if (playsAt(status) && roster.data) {
        groups.push({
            items: [
                {
                    id: INSTRUMENT,
                    label: m.events_instrumentHere(),
                    detail: att.instrument_kind
                        ? instrumentKindLabel(att.instrument_kind)
                        : m.common_noInstrument(),
                },
            ],
        });
    }
    return groups;
});

/** Open the board's menu for a musician, under the button clicked. */
function openMenu(att: AttendanceItem, click: MouseEvent) {
    menuAnchor = clickedButton(click);
    menuFor = att;
    menuOpen = true;
}

/** Record the board's answer for a musician. A new answer shows at once, as
 *  the round button's does, and the previous one comes back if the server
 *  refuses it. A new instrument shows once the server has it. */
function answerFor(
    att: AttendanceItem,
    status: string,
    instrumentId?: string | null,
) {
    if (writesBlocked()) return;
    if (instrumentId !== undefined) {
        boardAnswer.mutate({
            musicianId: att.musician_id,
            status,
            alternate_instrument_id: instrumentId,
        });
        return;
    }
    // An answer goes out as the round button's does: it shows at once, and
    // the previous one comes back if the server refuses it. Taken now: a
    // swipe while the request runs shows another event.
    const forEvent = eventId;
    const observer = new MutationObserver(queryClient, {
        ...boardQuickAttendanceOptions(
            slug,
            forEvent,
            att.musician_id,
            () => shownStatus(att),
            (shown) =>
                showStatus(
                    att,
                    shown === 'NOT_ANSWERED' ? null : shown,
                    forEvent,
                ),
        ),
        networkMode: 'always',
        meta: { invalidates: [qk.event(slug, forEvent)] },
    });
    observer
        .mutate({ status })
        .catch(() => {})
        .finally(() => observer.reset());
}

/** Act on what the board picked in a musician's menu. */
function pickInMenu(id: string) {
    const att = menuFor;
    menuOpen = false;
    if (!att) return;
    if (id === INSTRUMENT) {
        instrumentFor = att;
        instrumentOpen = true;
        return;
    }
    answerFor(att, id === CLEAR ? 'NOT_ANSWERED' : id);
}

/** Set the instrument a musician plays at this event, as the board. */
function pickInstrument(id: string) {
    const att = instrumentFor;
    instrumentOpen = false;
    if (!att || id === att.instrument_id) return;
    const status = shownStatus(att);
    if (!status) return;
    // The usual instrument is no alternate: it is stored as none.
    const usual = usualInstrument.get(att.musician_id) ?? null;
    answerFor(att, status, id === usual ? null : id);
}

// --- Guests -------------------------------------------------------------------

// Guests are invisible on an event until they have an answer, so the board
// picks the one it called in from the roster.
const addableGuests = $derived(
    isBoard
        ? (roster.data ?? []).filter(
              (mu) =>
                  mu.role === 'GUEST' &&
                  !mu.is_pending &&
                  !mu.has_left &&
                  !attendances.some((a) => a.musician_id === mu.id),
          )
        : [],
);
let showGuestPicker = $state(false);

// A swipe reuses this page for another event. Clear the answers waiting for
// the server and close the menus before the next event shows.
$effect.pre(() => {
    void eventId;
    return () => {
        shownAnswers = {};
        menuOpen = false;
        menuFor = null;
        instrumentOpen = false;
        instrumentFor = null;
        showGuestPicker = false;
        pickedSection = null;
    };
});

/** The event a guest is on their way onto. */
let addingGuestTo = $state<string | null>(null);

/** Bring a guest onto the event; they were asked outside the app, so the
 *  board records the answer it already got. The header button waits until
 *  the guest shows in the list. */
async function addGuest(musicianId: string) {
    const forEvent = eventId;
    if (writesBlocked() || addingGuestTo === forEvent) return;
    showGuestPicker = false;
    addingGuestTo = forEvent;
    try {
        await boardAnswer.mutateAsync({ musicianId, status: 'PRESENT' });
    } catch {
        // The toast says why.
    } finally {
        if (addingGuestTo === forEvent) addingGuestTo = null;
    }
}

const headerActions = $derived(
    addableGuests.length > 0
        ? [
              {
                  icon: UserPlus,
                  label: m.events_addGuest(),
                  onclick: () => {
                      showGuestPicker = true;
                  },
                  primary: true,
                  opensDialog: true,
                  pending: addingGuestTo === eventId,
              },
          ]
        : [],
);
</script>

<svelte:head>
	{#if !preview}
		<title>{m.eventDetail_musiciansHeading()} - {groupedLabel(event)} - Fanfaron.app</title>
	{/if}
</svelte:head>

<!-- The day beside the name: after a swipe, the lists of two rehearsals
     can look the same. -->
{#if !preview || committed}
	<PageHeader
		title={m.eventDetail_musiciansHeading()}
		subtitle={`${groupedLabel(event)} · ${eventShortDay(event)}`}
		actions={headerActions}
		backHref={eventHref}
	/>
{/if}

{#snippet row(
	att: AttendanceItem,
	controls: boolean,
	forEvent: string,
	withInstrument = false,
)}
	{@const person = {
		musicianId: att.musician_id,
		name: att.musician_name,
		avatar: att.avatar,
		email: att.email,
		phone: att.phone,
		hasLeft: att.has_left,
	}}
	{@const swapped = playsHere(att)}
	<li class="flex min-h-14 items-center gap-3 py-1 {att.has_left ? 'opacity-60' : ''}" data-musician={att.musician_name}>
		<MemberZone {slug} {person} class="flex-1 self-stretch">
			{#snippet children(name)}
				<div class="min-w-0 flex-1">
					<!-- The name, then on the same line the badge and, grouped by answer
					     or by meal, the instrument: the list no longer says the section.
					     The comment, when there is one, takes the second line. Grouped by
					     section, only an instrument other than the usual one shows. -->
					<div class="flex min-w-0 items-center gap-2">
						{@render name()}
						<!-- Top-aligned: on the baseline, a badge sticks out below the line,
						     makes it taller, and the name moves up as the badge appears. -->
						<MemberBadge left={att.has_left} guest={att.off_roster} class="shrink-0 self-start" />
						{#if withInstrument && att.instrument_kind}
							<span
								class="flex min-w-0 items-center gap-1 text-sm {swapped ? 'text-secondary-700-300' : 'text-surface-600-400'}"
								data-instrument
								data-plays-here={swapped ? '' : undefined}
							>
								<InstrumentIcon kind={att.instrument_kind} size={14} />
								<span class="truncate">{instrumentKindLabel(att.instrument_kind)}</span>
								{#if swapped}
									<span class="sr-only">{m.events_playsHere({ instrument: swapped })}</span>
								{/if}
							</span>
						{/if}
					</div>
					{#if swapped && !withInstrument}
						<p class="text-sm text-secondary-700-300" data-plays-here>{m.events_playsHere({ instrument: swapped })}</p>
					{/if}
					{#if att.comment}
						<Markdown content={att.comment} class="text-sm italic text-surface-600-400" />
					{/if}
				</div>
			{/snippet}
		</MemberZone>
		{#if controls && isBoard && !att.has_left}
			<!-- Drawn again for each event (see the key below). A tap walks the
			     answers as in the agenda; the menu clears one or sets the
			     instrument for this event. -->
			<AttendanceCycleButton
				currentStatus={shownStatus(att)}
				fanfareSlug={slug}
				{eventId}
				musician={{ id: att.musician_id, name: att.musician_name }}
				size={40}
				asks={att.musician_id === data.musician.id && !isOver(event)}
				onStatusChange={(status) => showStatus(att, status, forEvent)}
			/>
			{@const changing = answersHere.some((answer) => answer.instrument && answer.musicianId === att.musician_id)}
			<button
				type="button"
				class="relative grid size-12 shrink-0 place-items-center rounded-full text-surface-600-400 button-press"
				aria-label={m.events_answerMenu({ name: att.musician_name })}
				aria-haspopup="dialog"
				aria-busy={changing || undefined}
				onclick={(click) => { if (!changing) openMenu(att, click); }}
			>
				<PendingSpinner pending={changing} size={20}>
					<EllipsisVertical size={20} aria-hidden="true" />
				</PendingSpinner>
			</button>
		{:else}
			<AttendanceCycleButton
				readonly
				currentStatus={shownStatus(att)}
				fanfareSlug={slug}
				{eventId}
				musician={{ id: att.musician_id, name: att.musician_name }}
				size={controls ? 40 : 32}
				onStatusChange={() => {}}
			/>
		{/if}
	</li>
{/snippet}

<!-- Built again for each event: a swipe reuses this page, and an answer
     still on its way must report to the event it was given for. -->
{#key eventId}
{@const forEvent = untrack(() => eventId)}
<div class="space-y-4">
	<!-- One choice among a few, as everywhere in the app. Not tabs: each view
	     groups the same list another way. -->
	<SegmentedChoice
		options={VIEWS}
		value={shownView}
		onchange={(next) => { musiciansView.value = next; }}
		label={m.eventDetail_musiciansHeading()}
	/>

	<!-- A summary in the terms of the view, each count leading to its group
	     below. The meals view has its own count of meals. -->
	{#if shownView === 'answers'}
		<div class="border-b border-surface-200-800 pb-4">
			<AnswerCounts {totals} onpick={(status) => { pickedAnswer = status; }} />
		</div>
	{:else if shownView === 'sections' && sectionChips.length > 0}
		<div class="border-b border-surface-200-800 pb-4">
			<SectionSummary sections={sectionChips} heading={false} onpick={(anchor) => { pickedSection = anchor; }} />
		</div>
	{/if}

	{#if attendances.length === 0}
		<p class="text-sm text-surface-600-400">{m.eventDetail_noMusicians()}</p>
	{:else if shownView === 'sections'}
		<div class="divide-y divide-surface-200-800">
			{#each sections as group (sectionKey(group.instrumentId))}
				{@const key = sectionKey(group.instrumentId)}
				<section
					bind:this={sectionElements[key]}
					data-section={key}
					data-picked={pickedSection === key ? 'true' : undefined}
					class="scroll-mt-4 py-3 first:pt-0"
					aria-labelledby="{uid}-section-{key}"
				>
					<div class="rounded-lg transition-colors duration-500 {pickedSection === key ? 'bg-primary-500/10' : ''}">
						<div class="flex items-center justify-between">
							<h2 id="{uid}-section-{key}" class="flex items-center gap-2 text-sm font-semibold text-surface-600-400">
								<SectionDisc kind={group.instrumentKind} status={group.status} maybe={group.maybeCount} size={24} data-section-status={group.status ?? undefined} />
								{group.instrumentName}
								{#if group.status}
									<span class="sr-only">{PLAYABILITY_LABELS[group.status]()}</span>
								{/if}
							</h2>
							{#if group.minimumRequired != null}
								<span class="text-sm tabular-nums text-surface-600-400" data-section-count>
									{group.presentCount}{#if group.maybeCount > 0}<span class="text-warning-700-300" data-maybe-count>+{group.maybeCount}</span>{/if}/{group.minimumRequired}
								</span>
							{/if}
						</div>
						{#if group.attendances.length === 0}
							<p class="py-2 pl-8 text-sm text-surface-600-400">{m.eventDetail_nobody()}</p>
						{:else}
							<ul>
								{#each group.attendances as att (att.musician_id)}
									{@render row(att, true, forEvent)}
								{/each}
							</ul>
						{/if}
					</div>
				</section>
			{/each}
		</div>
	{:else if shownView === 'answers'}
		<div class="divide-y divide-surface-200-800">
			{#each byAnswer as group (group.status)}
				<!-- The highlight is rounded, the separator is not: the rounding goes
				     on a block inside, as in the sections view. -->
				<section
					bind:this={answerElements[group.status]}
					class="scroll-mt-4 py-3 first:pt-0"
					aria-labelledby="{uid}-answer-{group.status}"
					data-answer-group={group.status}
				>
					<div class="rounded-lg transition-colors duration-500 {pickedAnswer === group.status ? 'bg-primary-500/10' : ''}">
						<h2 id="{uid}-answer-{group.status}" class="flex items-center gap-2 text-sm font-semibold text-surface-600-400">
							<AnswerDisc status={group.status === 'NOT_ANSWERED' ? null : group.status} size={24} />
							{group.label}
							<span class="ml-auto font-normal">{group.attendances.length}</span>
						</h2>
						<ul>
							{#each group.attendances as att (att.musician_id)}
								{@render row(att, true, forEvent, true)}
							{/each}
						</ul>
					</div>
				</section>
			{/each}
		</div>
	{:else}
		<!-- The meals, as a summary like the other views: the meals to announce,
		     then each diet with its icon, the "maybe" in orange after the sure
		     ones. A tap on a diet leads to its group below. -->
		<div class="border-b border-surface-200-800 pb-4" data-meal-counts>
			<ul class="flex flex-wrap gap-1.5">
				<li class="flex h-9 items-center gap-1.5 px-1 text-sm font-semibold">
					<UtensilsCrossed size={18} class="shrink-0 text-surface-600-400" aria-hidden="true" />
					<span>{m.eventDetail_mealCount({ count: sureMeals })}</span>
					{#if maybeMeals > 0}
						<span class="text-warning-700-300">{m.eventDetail_mealsIfMaybe({ count: maybeMeals })}</span>
					{/if}
				</li>
				{#each dietTallies as tally (tally.diet ?? 'none')}
					{@const DietIcon = dietIcon(tally.diet)}
					<li data-diet={tally.diet ?? 'none'} data-count={tally.present}>
						<button
							type="button"
							class="relative flex h-9 items-center gap-1.5 rounded-full border border-surface-200-800 pl-2.5 pr-3 text-sm button-press"
							onclick={() => { pickedDiet = tally.diet ?? 'none'; }}
						>
							<DietIcon size={18} class="shrink-0 text-surface-600-400" aria-hidden="true" />
							<span class="sr-only">{dietLabel(tally.diet)}</span>
							<span class="font-semibold tabular-nums">{tally.present}</span>
							{#if tally.maybe > 0}
								<span class="text-warning-700-300 tabular-nums">+{tally.maybe}</span>
							{/if}
						</button>
					</li>
				{/each}
			</ul>
		</div>
		<div class="divide-y divide-surface-200-800">
			{#each byDiet as group (group.diet ?? 'none')}
				{@const DietIcon = dietIcon(group.diet)}
				{@const key = group.diet ?? 'none'}
				<section
					bind:this={dietElements[key]}
					class="scroll-mt-4 py-3 first:pt-0"
					aria-labelledby="{uid}-diet-{key}"
				>
					<div class="rounded-lg transition-colors duration-500 {pickedDiet === key ? 'bg-primary-500/10' : ''}">
						<h2 id="{uid}-diet-{key}" class="flex items-center gap-2 text-sm font-semibold text-surface-600-400">
							<DietIcon size={18} class="shrink-0" aria-hidden="true" />
							{dietLabel(group.diet)}
							<span class="ml-auto font-normal">{group.attendances.length}</span>
						</h2>
						<ul>
							{#each group.attendances as att (att.musician_id)}
								{@render row(att, false, forEvent, true)}
							{/each}
						</ul>
					</div>
				</section>
			{/each}
		</div>
	{/if}
</div>
{/key}

{#snippet menuRow(entry: MenuEntry, chosen: boolean)}
	<span class="flex items-center gap-3">
		{#if entry.id === INSTRUMENT}
			<InstrumentDisc kind={menuFor?.instrument_kind ?? null} size={28} />
		{:else}
			<AnswerDisc status={entry.id === CLEAR ? null : entry.id} size={28} />
		{/if}
		<span class="min-w-0">
			<span class="block {chosen ? 'font-semibold' : ''}">{entry.label}</span>
			{#if entry.detail}
				<span class="block text-sm text-surface-600-400">{entry.detail}</span>
			{/if}
		</span>
	</span>
{/snippet}

<!-- Not in the swipe previews, which never open them. -->
{#if isBoard && !preview}
	<PickerSheet
		bind:open={menuOpen}
		title={menuFor ? m.events_answerMenuTitle({ name: menuFor.musician_name }) : ''}
		groups={menuGroups}
		value={menuFor ? (shownStatus(menuFor) ?? '') : ''}
		itemId={(entry) => entry.id}
		itemLabel={(entry) => entry.label}
		item={menuRow}
		noSearch
		onpick={pickInMenu}
		anchor={() => menuAnchor}
	/>
	<InstrumentSheet
		bind:open={instrumentOpen}
		title={m.events_instrumentHere()}
		instruments={data.instruments}
		value={instrumentFor?.instrument_id ?? null}
		mine={instrumentFor ? (usualInstrument.get(instrumentFor.musician_id) ?? null) : null}
		mineLabel={instrumentFor?.musician_id === data.musician.id ? undefined : m.instruments_usual()}
		onpick={pickInstrument}
		anchor={() => menuAnchor}
	/>
	<GuestPicker bind:open={showGuestPicker} guests={addableGuests} onpick={addGuest} />
{/if}
