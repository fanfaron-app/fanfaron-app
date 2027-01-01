<script lang="ts">
import { Capacitor } from '@capacitor/core';
import { CapacitorCalendar } from '@ebarooni/capacitor-calendar';
import {
    CalendarDays,
    CalendarPlus,
    Check,
    ChevronDown,
    ChevronRight,
    ClipboardList,
    Clock,
    FileText,
    Layers,
    ListMusic,
    Lock,
    MapPin,
    MessageSquare,
    Music,
    Navigation,
    Pencil,
    Plus,
    ReceiptEuro,
    RotateCcw,
    Send,
    Share2,
    UserCheck,
    UtensilsCrossed,
} from '@lucide/svelte';
import {
    createMutation,
    createQuery,
    useMutationState,
} from '@tanstack/svelte-query';
import { tick, untrack } from 'svelte';
import type { Attachment } from '#lib/attachments.ts';
import AnswerCounts from '#lib/components/AnswerCounts.svelte';
import AttachmentGrid from '#lib/components/AttachmentGrid.svelte';
import AttendanceChoice from '#lib/components/AttendanceChoice.svelte';
import AttendanceCycleButton from '#lib/components/AttendanceCycleButton.svelte';
import Avatar from '#lib/components/Avatar.svelte';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import EventStatusDot from '#lib/components/EventStatusDot.svelte';
import EventStatusTag from '#lib/components/EventStatusTag.svelte';
import Fab from '#lib/components/Fab.svelte';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import InstrumentSheet from '#lib/components/InstrumentSheet.svelte';
import Markdown from '#lib/components/Markdown.svelte';
import MemberChip from '#lib/components/MemberChip.svelte';
import NoteCard from '#lib/components/NoteCard.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PickerSheet from '#lib/components/PickerSheet.svelte';
import PlayLink from '#lib/components/PlayLink.svelte';
import SectionSummary from '#lib/components/SectionSummary.svelte';
import { setlistLength, tunesLine } from '#lib/duration.ts';
import { writeErrorMessage } from '#lib/errors.ts';
import {
    type AttendanceItem,
    answerTotals,
    type Playability,
    sectionGroups,
    summarySections,
} from '#lib/event-musicians.ts';
import {
    deviceCalendarDates,
    eventWhenLines,
    formatEventRange,
    formatEventSpan,
    isOver,
} from '#lib/eventDates.ts';
import {
    eventLabel,
    eventRefLabel,
    eventTypeLabel,
    groupedLabel,
} from '#lib/eventTypes.ts';
import { type FeatureFlags, featureAvailable } from '#lib/features.ts';
import { showAnswer, showAnswerInEventLists } from '#lib/feed-answers.ts';
import { displayLocale, formatDayMonth } from '#lib/format.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import {
    DIET_ICONS,
    DIETS,
    type Diet,
    dietIcon,
    dietLabel,
    tallyDiets,
} from '#lib/logistics.ts';
import { buildMapUrl } from '#lib/map.ts';
import {
    ANSWER_KEY,
    type AnyWrite,
    type AttendanceAnswer,
    attendanceOptions,
    latestWrite,
    NoAnswerError,
    retryDetail,
    servedStatus,
    showAnswerAtOnce,
    shownAnswerStands,
    storedAnswer,
} from '#lib/mutations/attendance.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { ALL_SCOPE, setlistHref } from '#lib/nav.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import type { InstrumentOption } from '#lib/pieces.ts';
import {
    apiQuery,
    family,
    invalidateSection,
    qk,
    queryClient,
} from '#lib/query.ts';
import { shareThing } from '#lib/share.ts';
import { auth, currentUser } from '#lib/stores/auth.ts';
import { badges } from '#lib/stores/badges.ts';
import { toaster } from '#lib/toast.ts';
import { page } from '$app/state';

/** What this component reads: the band context of the layout, and the event
 * as the page (+page.svelte) takes it from the API's answer. The page renders
 * it for its own route, the activity feed and the swipe previews. */
interface Props {
    data: {
        fanfare: { slug: string; name: string } & FeatureFlags;
        musician: {
            id: string;
            is_board: boolean;
            primary_instrument_id: string | null;
        };
        instruments: InstrumentOption[];
        event: EventDetail;
        canEdit: boolean;
        attendances: AttendanceItem[];
        organizers: OrganizerItem[];
        playability: Playability;
        conflicts: ConflictItem[];
        setlists: AttachedSetlist[];
        attachments: Attachment[];
        previousEventId: string | null;
        nextEventId: string | null;
    };
    preview?: boolean;
    /** A swipe has committed to this preview: declare the header now, so the
     *  chrome names the panel sliding in rather than the one leaving. */
    committed?: boolean;
    backHref?: string;
}

let { data, preview = false, committed = false, backHref }: Props = $props();

const fanfareSlug = $derived(data.fanfare.slug);
const playabilityOn = $derived(featureAvailable(data.fanfare, 'playability'));
// Scope slug ('all' in the aggregated view, the band slug in mono): drives the
// back/return navigation so it stays in the scope the detail was opened from.
const scopeSlug = $derived(page.params.slug);

// The page (+page.svelte) mounts this once the cache has the event; read it
// via createQuery so the attendance mutation's invalidate refreshes the open
// detail. The page also leaves when the event is gone.
const query = createQuery(() => ({
    queryKey: qk.event(data.fanfare.slug, data.event.id),
    // biome-ignore lint/suspicious/noExplicitAny: raw event detail payload
    queryFn: (): Promise<any> =>
        apiQuery(`/api/fanfare/${data.fanfare.slug}/events/${data.event.id}`),
    initialData: {
        event: data.event,
        can_edit: data.canEdit,
        attendances: data.attendances,
        organizers: data.organizers,
        playability: data.playability,
        previous_event_id: data.previousEventId,
        next_event_id: data.nextEventId,
        setlists: data.setlists,
        attachments: data.attachments,
    },
}));

interface EventDetail {
    id: string;
    name: string | null;
    /** The code of its short link. Absent from a copy cached before the API
     *  sent it. */
    share_code?: string;
    start_date: string;
    end_date: string | null;
    all_day: boolean;
    location: string | null;
    gps_lat: number | null;
    gps_lon: number | null;
    notes: string | null;
    // Null for anyone but board members and this event's organizers — the API
    // strips it rather than trusting the client to hide it.
    private_notes: string | null;
    event_type: string | null;
    confirmation_status: string;
    /** On the band's public calendar once confirmed. Absent from an API older
     *  than it. */
    is_public?: boolean;
    meal_provided?: boolean;
    /** The festival, weekend or tour it is part of. Absent from an API older
     *  than groups. */
    group?: { id: string; name: string } | null;
    created_at: string;
    /** When the board deleted it, and the last day to restore it. Only the
     *  board still gets a deleted event. */
    deleted_at?: string | null;
    erased_on?: string | null;
    /** Whether the board still prepares it. Only the board gets a draft. */
    is_draft?: boolean;
}

interface OrganizerItem {
    musician_id: string;
    name: string;
    avatar: string | null;
    email: string | null;
    phone: string | null;
    has_left: boolean;
}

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

interface AttachedSetlist {
    id: string;
    name: string;
    tune_count: number;
    /** Absent from a copy cached before the API sent them. */
    duration_seconds?: number;
    untimed_count?: number;
    first_piece_id: string | null;
}

// query.data re-runs its readers on every status change of the query, such as
// a refetch that starts. A $derived re-runs them only when the data changes.
// Without it, a refetch shows the old answer again on a conflict the user
// just answered.
const detail = $derived(query.data);
const event: EventDetail = $derived(detail.event);
// Board members and this event's own organizers.
const canEdit: boolean = $derived(detail.can_edit ?? false);

// A deleted event only reads: the board restores it before anything else.
const deleted = $derived(!!event.deleted_at);
// Only the board sees a draft. Nobody answers it, shares it or claims for it.
const draft = $derived(!deleted && !!event.is_draft);
// The musicians see it, answer it and share it.
const open = $derived(!deleted && !draft);
// Whoever runs the event reads the counts and the meals, and so does the board
// on a deleted event.
const readsCounts = $derived(canEdit || deleted);

// Over, as the "upcoming" list has it: an event going on is still ahead.
const isPast = $derived(isOver(event));

// Mobile shows Share while the event is ahead, and Expenses always: a claim can
// come before the event (a train ticket bought in advance). On desktop both
// always show (the `primary` flag only gates mobile). A deleted event and a
// draft have neither: the band does not see them.
const detailActions = $derived([
    ...(open
        ? [
              {
                  icon: Share2,
                  label: m.eventDetail_share(),
                  onclick: shareEvent,
                  primary: !isPast,
                  // The share sheet and the clipboard are both local.
                  offlineSafe: true,
              },
              {
                  icon: ReceiptEuro,
                  // Board members manage the event's whole expense list; other members get
                  // a shortcut to file their own expense, pre-filled with this event.
                  label: data.musician.is_board
                      ? m.expenses_heading()
                      : m.expenses_newExpense(),
                  href: data.musician.is_board
                      ? `/fanfare/${fanfareSlug}/expenses/by-event/${event.id}`
                      : `/fanfare/${fanfareSlug}/expenses/new?event=${event.id}`,
                  primary: true,
                  // Board members are only navigating, to a list that may well be cached;
                  // for everyone else this opens a creation form, which needs the server.
                  offlineSafe: data.musician.is_board,
              },
          ]
        : []),
    // Deleting the event lives in its edit page, not here: reading and
    // destroying are different intents.
    ...(canEdit
        ? [
              {
                  icon: Pencil,
                  label: m.common_edit(),
                  href: `/fanfare/${fanfareSlug}/events/${event.id}/edit`,
              },
          ]
        : []),
]);
const attendances: AttendanceItem[] = $derived(detail.attendances);
const organizers: OrganizerItem[] = $derived(detail.organizers);
const playability: Playability | null = $derived(detail.playability);
const previousEventId: string | null = $derived(detail.previous_event_id);
const nextEventId: string | null = $derived(detail.next_event_id);
// Overwritten for a moment when I answer a conflicting event; the next data
// from the query replaces it.
let conflicts: ConflictItem[] = $derived(detail.event.conflicts ?? []);
const setlists: AttachedSetlist[] = $derived(detail.setlists ?? []);
const attachments: Attachment[] = $derived(detail.attachments ?? []);

async function reloadEvent() {
    // Refetch the cached event; the values derived from the query follow.
    await query.refetch();
}

// Patch my_status of an event in every cached event list and in the activity
// page (its imminent band and feed), so they reflect the detail change at once.
function syncListStatus(
    status: string | null,
    eventId: string = event.id,
    alternateKind?: string | null,
) {
    showAnswer(eventId, status);
    showAnswerInEventLists(eventId, status, alternateKind);
}

/** The instrument of my answer, as the list shows it: its kind when it is
 *  not my main one, null otherwise. */
function alternateKind(): string | null {
    return getAlternateInstrumentId() ? (chosenInstrument?.kind ?? null) : null;
}

/** Apply an answer given on a conflicting event, optimistically. */
function setConflictStatus(eventId: string, status: string | null) {
    conflicts = conflicts.map((c) =>
        c.event_id === eventId ? { ...c, my_status: status } : c,
    );
    syncListStatus(status, eventId);
}

function getAlternateInstrumentId(): string | null {
    if (!selectedInstrumentId) return null;
    if (selectedInstrumentId === data.musician.primary_instrument_id)
        return null;
    return selectedInstrumentId;
}

/** Show my answer for an event at once, here and in the lists. */
function showMyAnswer(eventId: string, status: string | null) {
    const shown = status === 'NOT_ANSWERED' ? null : status;
    shownAnswers = { ...shownAnswers, [eventId]: shown };
    syncListStatus(
        shown,
        eventId,
        eventId === event.id ? alternateKind() : undefined,
    );
}

// My answer shows at once, as with the agenda's button. If the server refuses
// it, the previous one comes back and a toast says why. Taken when the answer
// is given: a swipe may show another event before it settles.
const quickAnswer = createMutation(() => {
    const forEvent = event.id;
    return {
        ...attendanceOptions(fanfareSlug, forEvent),
        ...showAnswerAtOnce<unknown, AttendanceAnswer>(
            () => myAnswerNow(forEvent) ?? null,
            (status) => showMyAnswer(forEvent, status),
            m.dashboard_attendanceError,
        ),
        // A key per event: after a swipe, the answer on its way keeps these
        // options instead of taking those of the event shown.
        mutationKey: [...ANSWER_KEY, forEvent],
        // Offline, the retries run out and the answer goes back, rather than
        // waiting paused until the network returns.
        networkMode: 'always' as const,
        meta: { invalidates: [qk.event(fanfareSlug, forEvent)] },
    };
});

/** Whether a write is my answer to an event, from this page or the agenda. */
function isMyAnswer(write: AnyWrite, forEvent: string): boolean {
    const key = write.options.mutationKey;
    if (key?.[0] !== ANSWER_KEY[0] || key[1] !== forEvent) return false;
    // The board answers for its own row on the musician list and the table.
    return key.length === 2 || key[2] === data.musician.id;
}

/** My latest answer to an event from this device. */
function myLatestAnswer(forEvent: string) {
    return latestWrite((write) => isMyAnswer(write, forEvent));
}

/** My answer to an event as it stands now: the one shown on the page, unless
 *  the server refused it, or the server's. None for an event the page no
 *  longer shows and has no answer for. */
function myAnswerNow(forEvent: string): string | undefined {
    if (
        forEvent in shownAnswers &&
        myLatestAnswer(forEvent)?.state.status !== 'error'
    ) {
        return shownAnswers[forEvent] ?? 'NOT_ANSWERED';
    }
    if (forEvent === event.id) return myCurrentStatus ?? 'NOT_ANSWERED';
    return undefined;
}

// The instrument and the comment of my answer. The page shows them once the
// server has them, from the refetched event. They queue behind my answer, and
// send it as it stands when their turn comes: an answer the server refused
// has gone back by then, and must not be sent again.
const answer = createMutation(() => {
    // Taken now: the scope of all bands changes band and musician on a swipe.
    const forEvent = event.id;
    const forBand = fanfareSlug;
    const me = data.musician.id;
    return {
        ...attendanceOptions(forBand, forEvent),
        mutationKey: ['my-answer-details', forEvent],
        retry: retryDetail,
        mutationFn: (details: AttendanceAnswer) => {
            const status = storedAnswer(
                (write) => isMyAnswer(write, forEvent),
                qk.event(forBand, forEvent),
                (detail) => servedStatus(detail, me),
            );
            if (!status || status === 'NOT_ANSWERED') {
                return Promise.reject(new NoAnswerError());
            }
            return writeJson(
                'PUT',
                `/api/fanfare/${forBand}/events/${forEvent}/attendance`,
                { ...details, status },
            );
        },
        // The page waits for the answer to roll a choice back. Paused while
        // offline, it would wait until the network returns: the retries run
        // out instead, and the choice goes back.
        networkMode: 'always' as const,
        // After a swipe, the event the details went to is read again, not the
        // one shown.
        onSuccess: () =>
            forEvent === event.id
                ? reloadEvent()
                : queryClient.invalidateQueries({
                      queryKey: qk.event(forBand, forEvent),
                  }),
    };
});

/** Send my answer for this event. True once the server has it. */
async function sendAnswer(status: string): Promise<boolean> {
    if (writesBlocked()) return false;
    try {
        await answer.mutateAsync({
            status,
            alternate_instrument_id: getAlternateInstrumentId(),
            comment: myComment.trim() || null,
        });
        return true;
    } catch {
        return false;
    }
}

/** Answer for this event. */
function setStatus(status: string) {
    if (writesBlocked()) return;
    quickAnswer.mutate({
        status,
        alternate_instrument_id: getAlternateInstrumentId(),
        comment: myComment.trim() || null,
    });
}

/** Why my comment did not reach the server, until it does. */
let commentError = $state<string | null>(null);

// The page is reused from one event to the next: a comment refused on one
// says nothing of the other.
$effect(() => {
    void event.id;
    return () => {
        commentError = null;
    };
});

/** Save the comment of my answer, when it changed. */
async function saveComment() {
    // The answer shown, not the server's: an answer still on its way would be
    // overwritten by the one this sends after it.
    if (!myShownStatus || myShownStatus === 'NOT_ANSWERED') return;
    if ((myComment.trim() || null) === (myAttendance?.comment ?? null)) {
        commentError = null;
        return;
    }
    if (writesBlocked()) return;
    try {
        await answer.mutateAsync({
            status: myShownStatus,
            alternate_instrument_id: getAlternateInstrumentId(),
            comment: myComment.trim() || null,
        });
        commentError = null;
    } catch (err) {
        // With no answer left, the comment has nowhere to go: the refusal
        // of the answer already said why.
        commentError =
            err instanceof NoAnswerError
                ? null
                : writeErrorMessage(err, m.autosave_notSaved);
    }
}

/** Save the instrument I play at this event. True once the server has it. */
async function saveInstrument(): Promise<boolean> {
    if (!myShownStatus || myShownStatus === 'NOT_ANSWERED') return false;
    return sendAnswer(myShownStatus);
}

/** Switch to another instrument, and back if the server did not take it. */
async function pickInstrument(id: string) {
    const previous = selectedInstrumentId;
    if (id === previous) return;
    // Taken now: a swipe may show another event once the server answers.
    const forEvent = event.id;
    selectedInstrumentId = id;
    const saved = await saveInstrument();
    if (forEvent !== event.id) return;
    if (!saved) {
        selectedInstrumentId = previous;
        return;
    }
    // The list shows the instrument beside my answer.
    showAnswerInEventLists(forEvent, myShownStatus, alternateKind());
}

/** A setlist's page, as in the library, in the scope the event was opened
 *  from: the all-bands view stays the all-bands view. With `read`, the page
 *  opens on its first tune, full-screen. */
function setlistLink(sl: AttachedSetlist, read = false): string {
    return setlistHref({
        isAll: scopeSlug === ALL_SCOPE,
        slug: fanfareSlug,
        setlistId: sl.id,
        read,
    });
}

async function addToCalendar() {
    const platform = Capacitor.getPlatform();
    if (platform === 'ios' || platform === 'android') {
        await CapacitorCalendar.createEventWithPrompt({
            title: groupedLabel(event),
            ...deviceCalendarDates(event, platform),
            location: event.location ?? undefined,
            description: event.notes ?? undefined,
        });
    } else {
        window.open(
            `/api/fanfare/${fanfareSlug}/events/${event.id}/export.ics`,
        );
    }
}

function shareEvent() {
    const lines = [formatEventRange(event)];
    if (event.location) lines.push(event.location);
    return shareThing({
        slug: fanfareSlug,
        kind: 'event',
        id: event.id,
        code: event.share_code,
        title: groupedLabel(event),
        text: lines.join('\n'),
    });
}

const myAttendance = $derived(
    attendances.find((a) => a.musician_id === data.musician.id) ?? null,
);

const myCurrentStatus = $derived(myAttendance?.status ?? null);

/** My answers shown at once, by event, until the reloaded event has them.
 *  A reload between two taps still holds the first answer: the second one
 *  stays shown until the server has it too. */
let shownAnswers = $state<Record<string, string | null>>({});
/** My answers' writes and their states, to follow them as they change. */
const myWrites = useMutationState({
    filters: { mutationKey: ANSWER_KEY },
    select: (write) => `${write.mutationId}:${write.state.status}`,
});
// Each answer shown stands as long as its latest write says so. Taps that come
// back to the server's answer keep it shown while the earlier ones land. An
// answer refused goes, and so does the one put back after it: that one may be
// an earlier tap, which the server never had either. An event swiped away
// keeps its answer only while it is on its way.
$effect.pre(() => {
    // The list is updated in place: read its items to follow them. A read of
    // the event may end an answer stored before it.
    void myWrites.join();
    void query.dataUpdatedAt;
    void query.fetchStatus;
    const current = event.id;
    const served = myCurrentStatus ?? 'NOT_ANSWERED';
    const ids = Object.keys(shownAnswers);
    const standing = ids.filter((id) =>
        shownAnswerStands(
            myLatestAnswer(id),
            shownAnswers[id],
            id === current ? served : undefined,
            qk.event(fanfareSlug, id),
        ),
    );
    if (standing.length === ids.length) return;
    shownAnswers = Object.fromEntries(
        standing.map((id) => [id, shownAnswers[id]]),
    );
});

/** My answer as the page shows it: the one just given, or the server's. */
const myShownStatus = $derived(
    event.id in shownAnswers ? shownAnswers[event.id] : myCurrentStatus,
);

// --- The status row ---------------------------------------------------------

/** A status the board just picked, shown until the event is loaded again. */
let pickedStatus = $state<{ eventId: string; status: string } | null>(null);
const shownConfirmation: string = $derived(
    pickedStatus?.eventId === event.id
        ? pickedStatus.status
        : event.confirmation_status,
);

/** What a status reads as. */
function statusLabel(status: string): string {
    if (status === 'CONFIRMED') return m.events_confirmed();
    if (status === 'CANCELLED') return m.events_cancelled();
    return m.events_toConfirm();
}

const confirmationLabel = $derived(
    deleted
        ? m.events_deleted()
        : draft
          ? m.events_draft()
          : statusLabel(shownConfirmation),
);

/** Under "Draft": the status it is published with, and who sees it. */
const draftLine = $derived(
    !draft
        ? null
        : event.confirmation_status === 'CONFIRMED'
          ? m.eventDetail_draftConfirmed()
          : m.eventDetail_draftPending(),
);

/** Under "Deleted": the status a restoration brings back, and the last day to
 *  restore. */
const deletedLine = $derived.by(() => {
    if (!deleted || !event.erased_on) return null;
    const date = formatDayMonth(event.erased_on, true);
    if (event.confirmation_status === 'CONFIRMED')
        return m.eventDetail_deletedConfirmed({ date });
    if (event.confirmation_status === 'CANCELLED')
        return m.eventDetail_deletedCancelled({ date });
    return m.eventDetail_deletedPending({ date });
});

// Said under the status, so nobody is surprised to find the event on the
// band's website. A cancelled event leaves the public calendar.
const publicLine = $derived(
    !open || !event.is_public || shownConfirmation === 'CANCELLED'
        ? null
        : shownConfirmation === 'CONFIRMED'
          ? m.eventDetail_onPublicCalendar()
          : m.eventDetail_onPublicCalendarOnceConfirmed(),
);

const STATUS_CHOICES = $derived([
    {
        items: ['PENDING', 'CONFIRMED', 'CANCELLED'].map((status) => ({
            id: status,
            label: statusLabel(status),
        })),
    },
]);
let statusMenuOpen = $state(false);
/** The event whose status change is on its way to the server. */
let statusSavingFor = $state<string | null>(null);
const statusSaving = $derived(statusSavingFor === event.id);
let statusButton: HTMLButtonElement | undefined = $state();

/** Set the event's status from its page, as the edit form does. */
async function pickStatus(status: string) {
    statusMenuOpen = false;
    // One change at a time: two requests in flight could land out of order.
    if (status === shownConfirmation || statusSaving || writesBlocked()) return;
    // Taken now: a swipe while the request runs shows another event.
    const forEvent = event.id;
    const slug = fanfareSlug;
    pickedStatus = { eventId: forEvent, status };
    statusSavingFor = forEvent;
    try {
        await writeJson('PATCH', `/api/fanfare/${slug}/events/${forEvent}`, {
            confirmation_status: status,
        });
        // The server has it: keep it in the cache, so a reload that fails
        // does not bring the old status back.
        queryClient.setQueryData(
            qk.event(slug, forEvent),
            // biome-ignore lint/suspicious/noExplicitAny: raw event detail payload
            (old: any) =>
                old
                    ? {
                          ...old,
                          event: { ...old.event, confirmation_status: status },
                      }
                    : old,
        );
        // The agenda shows the status too, and the menu's count leaves out
        // cancelled events.
        invalidateSection('events', 'event');
        badges.refresh();
    } catch (err) {
        toaster.error({
            description: writeErrorMessage(err, m.autosave_notSaved),
        });
    }
    if (statusSavingFor === forEvent) statusSavingFor = null;
    if (pickedStatus?.eventId === forEvent) pickedStatus = null;
}

/** The event being restored. */
let restoringId = $state<string | null>(null);
const restoring = $derived(restoringId === event.id);

/** Read again what shows an event that joins the band, until the page shows
 *  it: the same lists as its deletion. Its claims and its group come back
 *  too. */
async function refreshReturned() {
    badges.refresh();
    for (const section of [
        'events',
        'eventGroups',
        'eventGroup',
        'expenses',
        'expense',
    ] as const)
        void queryClient.invalidateQueries({ queryKey: family(section) });
    await queryClient.invalidateQueries({ queryKey: family('event') });
}

/** Bring a deleted event back to the band, with its answers. */
async function restore() {
    if (restoring || writesBlocked()) return;
    // Taken now: a swipe while the request runs shows another event.
    const forEvent = event.id;
    const slug = fanfareSlug;
    restoringId = forEvent;
    try {
        await writeJson(
            'POST',
            `/api/fanfare/${slug}/events/${forEvent}/restore`,
        );
        // The row stays busy until the page shows the event again.
        await refreshReturned();
    } catch (err) {
        toaster.error({
            description: writeErrorMessage(err, m.events_failedToRestore),
        });
    }
    if (restoringId === forEvent) restoringId = null;
}

let publishOpen = $state(false);

/** Show a draft to the band. Resolves to why it failed, for the dialog. */
async function publish(): Promise<string | undefined> {
    if (writesBlocked()) return;
    try {
        await writeJson(
            'POST',
            `/api/fanfare/${fanfareSlug}/events/${event.id}/publish`,
        );
    } catch (err) {
        return writeErrorMessage(err, m.events_failedToPublish);
    }
    await refreshReturned();
}

let myComment = $state('');
let selectedInstrumentId = $state('');
let instrumentSheetOpen = $state(false);
let instrumentButton: HTMLButtonElement | undefined = $state();
const chosenInstrument = $derived(
    data.instruments.find(
        (instrument: { id: string }) => instrument.id === selectedInstrumentId,
    ) ?? null,
);

// The saved comment, copied into the field when another event shows or when
// the server holds a new one. A refetch (back on the tab, another write)
// brings a new copy of the same comment: that leaves the text being typed
// alone, and so does a change that lands while the field is in use.
let syncedComment: string | null = null;
$effect(() => {
    const saved = myAttendance?.comment ?? '';
    const key = `${event.id}\n${saved}`;
    if (key === syncedComment) return;
    const typing = untrack(
        () => commentField != null && document.activeElement === commentField,
    );
    syncedComment = key;
    if (!typing) myComment = saved;
});

// --- My diet, when a meal is provided ---------------------------------------

/** A diet I just picked, shown until the profile is read again. */
let pickedDiet = $state<Diet | null>(null);
const myDiet: Diet | null = $derived(
    pickedDiet ?? ($currentUser?.diet as Diet | null | undefined) ?? null,
);
const MyDietIcon = $derived(myDiet ? DIET_ICONS[myDiet] : UtensilsCrossed);
const DIET_CHOICES = $derived([
    { items: DIETS.map((diet) => ({ id: diet, label: dietLabel(diet) })) },
]);
let dietMenuOpen = $state(false);
let dietButton: HTMLButtonElement | undefined = $state();

/** Set my diet in my profile, as the profile page does. It counts in the
 *  meals of this event, and of every other one. */
async function pickDiet(diet: string) {
    dietMenuOpen = false;
    if (diet === myDiet || writesBlocked()) return;
    pickedDiet = diet as Diet;
    try {
        await writeJson('PATCH', '/api/auth/profile', { diet });
        await auth.check(true);
        // The meal count of the event reads the diets of its musicians.
        invalidateSection('events', 'event');
    } catch (err) {
        // Only a failed save goes back to the stored diet. After a saved one,
        // the picked diet stays shown even if the profile could not be read
        // again.
        pickedDiet = null;
        toaster.error({
            description: writeErrorMessage(err, m.autosave_notSaved),
        });
    }
}

/** The event whose comment field I opened. Keyed on the event, as the page
 *  is reused from one event to the next. */
let commentOpenFor = $state<string | null>(null);
let commentField: HTMLTextAreaElement | undefined = $state();

// The comment is a row, like the rest of the answer: its text, or "Add a
// comment" when there is none. A tap turns it into a field; leaving the field
// turns it back. A field in use stays open while its text is erased, and so
// does one whose save failed, to retry.
const commentEditing = $derived(
    commentOpenFor === event.id || commentError !== null,
);

/** Open the comment field, with the cursor in it. */
async function openComment() {
    commentOpenFor = event.id;
    await tick();
    commentField?.focus();
}

/** Save the comment on leaving its field, and show it as a row again. */
function leaveComment() {
    void saveComment();
    commentOpenFor = null;
}

$effect(() => {
    selectedInstrumentId =
        myAttendance?.instrument_id ??
        data.musician.primary_instrument_id ??
        '';
});

// The date on its two lines: the day, then the times.
const when = $derived(eventWhenLines(event));

// A row of the event's header, and the action at its end (MD3 list item).
const HEADER_ROW =
    'relative flex min-h-14 w-full items-center gap-4 rounded-xl px-3 py-1 text-left row-press transition-colors hover:bg-surface-100-900';
// The same disc as the action buttons of the lists (the setlists' play
// button, the agenda's quick answer), so an action looks the same everywhere.
const HEADER_ACTION =
    'grid size-10 shrink-0 place-items-center rounded-full bg-primary-500/20 text-primary-800-200';

const mapUrl = $derived(
    event.location
        ? buildMapUrl(event.location, event.gps_lat, event.gps_lon)
        : null,
);

// Unique per instance: the swipe previews mount this page twice more.
const uid = $props.id();

// The board's count of each section, shown in "Who is coming": only with
// required headcounts on, since without them the counts have no target to be
// read against.
const summary = $derived(
    data.musician.is_board && playabilityOn
        ? summarySections(
              sectionGroups(attendances, data.instruments, playability),
              playability,
          )
        : null,
);

// The counts of the "who is coming" rows at the top of the event.
const answerTotalsNow = $derived(answerTotals(attendances));

// For a musician, the faces and names of those who come instead.
const presentMusicians = $derived(
    attendances.filter((a) => a.status === 'PRESENT'),
);
/** How many faces show before "+n". */
const FACES = 5;
/** How many names are spelled out before "and n more". */
const NAMES = 2;
// "Anne, Éloi and 12 more".
const presentNames = $derived.by(() => {
    const names = presentMusicians.slice(0, NAMES).map((a) => a.musician_name);
    const rest = presentMusicians.length - names.length;
    if (rest > 0) names.push(m.eventDetail_othersCount({ count: rest }));
    return new Intl.ListFormat(displayLocale(), { type: 'conjunction' }).format(
        names,
    );
});
const dietTallies = $derived(tallyDiets(attendances));
const mealTotals = $derived(
    dietTallies.reduce(
        (sum, tally) => ({
            present: sum.present + tally.present,
            maybe: sum.maybe + tally.maybe,
        }),
        { present: 0, maybe: 0 },
    ),
);

/** The event's musician list, in the band's own scope like its edit page. */
const musiciansHref = $derived(
    `/fanfare/${fanfareSlug}/events/${event.id}/musicians`,
);
</script>

<svelte:head>
	{#if !preview}
		<title>{groupedLabel(event)} - {data.fanfare.name} - Fanfaron.app</title>
	{/if}
</svelte:head>

{#if !preview || committed}
	<!-- The kind of event under its name, as the band's name is in the all-bands
	     view. Not for an event without a name: its title already says it. -->
	<PageHeader
		title={eventLabel(event)}
		subtitle={event.name && event.event_type ? eventTypeLabel(event.event_type) : null}
		actions={detailActions}
		backHref={backHref ?? `/fanfare/${scopeSlug}/events`}
	/>
{/if}

<section class="space-y-6">
	<div class="space-y-3">
		<!-- MD3 list rows: the whole row is the target, and the action at its
		     end says what a tap does. On a cancelled event, their text turns
		     grey. -->
		<div class="-mx-3 {shownConfirmation === 'CANCELLED' && !deleted ? 'text-surface-600-400' : ''}">
			<!-- The status comes first: it says whether the event takes place.
			     Whoever runs the event changes it here; the others only read it. -->
			{#snippet statusText()}
				<span class="grid size-6 shrink-0 place-items-center"><EventStatusDot status={deleted ? 'DELETED' : draft ? 'DRAFT' : shownConfirmation} size="row" decorative /></span>
				<span class="min-w-0 flex-1">
					<span class="block">{confirmationLabel}</span>
					{#if deletedLine ?? draftLine ?? publicLine}
						<span class="block text-sm text-surface-600-400">{deletedLine ?? draftLine ?? publicLine}</span>
					{/if}
				</span>
			{/snippet}
			{#if deleted && data.musician.is_board && !preview}
				<button
					use:writeGuard
					type="button"
					class="{HEADER_ROW} aria-disabled:opacity-60"
					aria-busy={restoring}
					aria-disabled={restoring}
					onclick={() => void restore()}
					data-event-status
				>
					{@render statusText()}
					<span class={HEADER_ACTION}>
						<RotateCcw size={20} aria-hidden="true" />
						<span class="sr-only">{m.events_restore()}</span>
					</span>
				</button>
			{:else if draft && data.musician.is_board && !preview}
				<button
					use:writeGuard
					type="button"
					class={HEADER_ROW}
					aria-haspopup="dialog"
					onclick={() => { publishOpen = true; }}
					data-event-status
				>
					{@render statusText()}
					<span class={HEADER_ACTION}>
						<Send size={20} aria-hidden="true" />
						<span class="sr-only">{m.events_publish()}</span>
					</span>
				</button>
			{:else if canEdit && !preview}
				<button
					bind:this={statusButton}
					use:writeGuard
					type="button"
					class="{HEADER_ROW} aria-disabled:opacity-60"
					aria-haspopup="dialog"
					aria-expanded={statusMenuOpen}
					aria-busy={statusSaving}
					aria-disabled={statusSaving}
					onclick={() => {
						// Still focusable while saving, so the menu can give the
						// focus back to it; a tap does nothing until the server
						// answers.
						if (!statusSaving) statusMenuOpen = true;
					}}
					data-event-status
				>
					{@render statusText()}
					<span class={HEADER_ACTION}>
						<ChevronDown size={20} aria-hidden="true" />
						<span class="sr-only">{m.eventDetail_changeStatus()}</span>
					</span>
				</button>
				<PickerSheet
					bind:open={statusMenuOpen}
					title={m.eventEdit_status()}
					groups={STATUS_CHOICES}
					value={shownConfirmation}
					itemId={(choice) => choice.id}
					itemLabel={(choice) => choice.label}
					noSearch
					onpick={(status) => void pickStatus(status)}
					anchor={() => statusButton ?? null}
				>
					{#snippet item(choice)}
						<span class="flex items-center gap-3">
							<EventStatusDot status={choice.id} decorative />
							{choice.label}
						</span>
					{/snippet}
				</PickerSheet>
			{:else}
				<div class="flex min-h-14 items-center gap-4 px-3 py-1" data-event-status>
					{@render statusText()}
				</div>
			{/if}
			{#if event.group}
				<!-- The festival, weekend or tour it is part of: its page lists the
				     other events. -->
				<a
					href={scopeSlug === ALL_SCOPE
					? `/fanfare/${ALL_SCOPE}/events/groups/${event.group.id}?f=${fanfareSlug}`
					: `/fanfare/${fanfareSlug}/events/groups/${event.group.id}`}
					class={HEADER_ROW}
					aria-label={m.eventGroups_partOf({ name: event.group.name })}
					data-event-group
				>
					<Layers size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
					<span class="min-w-0 flex-1">
						<span class="block">{event.group.name}</span>
						<span class="block text-sm text-surface-600-400">{m.eventGroups_kind()}</span>
					</span>
					<span class={HEADER_ACTION}><ChevronRight size={20} aria-hidden="true" /></span>
				</a>
			{/if}
			{#snippet whenText()}
				<CalendarDays size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
				<span class="min-w-0 flex-1">
					<span class="block">{when.day}</span>
					{#if when.detail}
						<span class="block text-sm text-surface-600-400">{when.detail}</span>
					{/if}
				</span>
			{/snippet}
			{#if !open}
				<div class="flex min-h-14 items-center gap-4 px-3 py-1">
					{@render whenText()}
				</div>
			{:else}
				<button type="button" class={HEADER_ROW} onclick={addToCalendar}>
					{@render whenText()}
					<span class={HEADER_ACTION}>
						<CalendarPlus size={20} aria-hidden="true" />
						<span class="sr-only">{m.eventDetail_addToCalendar()}</span>
					</span>
				</button>
			{/if}
			{#if event.location}
				{#if mapUrl}
					<a
						href={mapUrl}
						target="_blank"
						rel="noopener noreferrer"
						class={HEADER_ROW}
						aria-label={m.activity_directionsTo({ place: event.location })}
					>
						<MapPin size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
						<span class="min-w-0 flex-1">{event.location}</span>
						<span class={HEADER_ACTION}><Navigation size={20} aria-hidden="true" /></span>
					</a>
				{:else}
					<div class="flex min-h-14 items-center gap-4 px-3 py-1">
						<MapPin size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
						<span class="min-w-0 flex-1">{event.location}</span>
					</div>
				{/if}
			{/if}
			{#if organizers.length > 0}
				<!-- Not a row to tap: each organizer opens their own card. -->
				<div class="flex min-h-14 items-center gap-4 px-3 py-1" data-organizers>
					<ClipboardList size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
					<div class="min-w-0 flex-1">
						<span class="block text-sm text-surface-600-400">{m.eventDetail_organizers({ count: organizers.length })}</span>
						<div class="mt-1 flex flex-wrap items-center gap-2">
							{#each organizers as organizer (organizer.musician_id)}
								{@const person = {
									musicianId: organizer.musician_id,
									name: organizer.name,
									avatar: organizer.avatar,
									email: organizer.email,
									phone: organizer.phone,
									hasLeft: organizer.has_left,
								}}
								<MemberChip slug={fanfareSlug} {person} />
							{/each}
						</div>
					</div>
				</div>
			{/if}
			<!-- Who is coming, as rows like the ones above: for the board, the
			     count of each section first; then the count of each answer; for
			     whoever runs the event, the meals. Each leads to the musician list,
			     on its own view. Nobody answers a draft: it has none of them. -->
			{#if summary && summary.length > 0 && !draft}
				<!-- Not a row to tap: each tile opens the list on its section, and
				     the button at the end opens it on the sections view. -->
				<div class="flex min-h-14 items-center gap-4 px-3 py-2">
					<Music size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
					<div class="min-w-0 flex-1">
						<SectionSummary
							sections={summary}
							href={(anchor) => `${musiciansHref}?section=${encodeURIComponent(anchor)}`}
							allHref="{musiciansHref}?view=sections"
						/>
					</div>
					<a href="{musiciansHref}?view=sections" class="relative touch-target {HEADER_ACTION} button-press" data-sections-list>
						<ChevronRight size={20} aria-hidden="true" />
						<span class="sr-only">{m.eventDetail_allSections()}</span>
					</a>
				</div>
			{/if}
			{#if !draft}
			<a href="{musiciansHref}?view=answers" class={HEADER_ROW} data-attendance-summary>
				<UserCheck size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
				<span class="min-w-0 flex-1 py-2">
					<span class="sr-only">{m.eventDetail_whoIsComing()}</span>
					<!-- Whoever runs the event reads the counts; a musician
					     wants to see who will be there. -->
					{#if readsCounts}
						<AnswerCounts totals={answerTotalsNow} />
					{:else if presentMusicians.length > 0}
						<span class="flex items-center gap-3" data-present-faces>
							<span class="flex shrink-0" aria-hidden="true">
								{#each presentMusicians.slice(0, FACES) as att, index (att.musician_id)}
									<span class="separator-ring -m-0.5 rounded-full {index > 0 ? '-ml-2.5' : ''}">
										<Avatar avatar={att.avatar} name={att.musician_name} />
									</span>
								{/each}
								{#if presentMusicians.length > FACES}
									<span class="separator-ring -m-0.5 -ml-2.5 grid size-9 place-items-center rounded-full bg-surface-200-800 text-xs font-semibold">+{presentMusicians.length - FACES}</span>
								{/if}
							</span>
							<span class="min-w-0 text-sm">{presentNames}</span>
						</span>
					{:else}
						<span class="text-surface-600-400">{m.eventDetail_nobodyComingYet()}</span>
					{/if}
				</span>
				<span class={HEADER_ACTION}><ChevronRight size={20} aria-hidden="true" /></span>
			</a>
			{/if}
			{#if readsCounts && event.meal_provided && !draft}
				<a href="{musiciansHref}?view=meals" class={HEADER_ROW} data-meal-total>
					<UtensilsCrossed size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
					<span class="min-w-0 flex-1">
						<span class="block">
							{m.eventDetail_mealCount({ count: mealTotals.present })}
							{#if mealTotals.maybe > 0}
								<span class="text-warning-700-300">{m.eventDetail_mealsIfMaybe({ count: mealTotals.maybe })}</span>
							{/if}
						</span>
						<!-- The count of each diet, with its icon: what the caterer is
						     told. The "maybe" of a diet follow its count, in orange. -->
						{#if dietTallies.length > 0}
							<span class="flex flex-wrap gap-x-3 gap-y-0.5 text-sm text-surface-600-400" data-diet-counts>
								{#each dietTallies as tally (tally.diet ?? 'none')}
									{@const DietIcon = dietIcon(tally.diet)}
									<span class="inline-flex items-center gap-1" data-diet={tally.diet ?? 'none'}>
										<DietIcon size={16} aria-hidden="true" />
										<span class="sr-only">{dietLabel(tally.diet)}</span>
										<span class="tabular-nums">{tally.present}</span>
										{#if tally.maybe > 0}
											<span class="text-warning-700-300 tabular-nums">+{tally.maybe}</span>
										{/if}
									</span>
								{/each}
							</span>
						{/if}
					</span>
					<span class={HEADER_ACTION}><ChevronRight size={20} aria-hidden="true" /></span>
				</a>
			{/if}
		</div>

	</div>

	<!-- Before my answer, which they may change: each event at the same
	     time, or on the same day, can be answered on the spot. Rows as in the setlists' box: the band's logo,
	     the kind of clash in the agenda's colours (overlap in error, same day
	     in warning) and the other event's status, then which event, when and
	     in which band. The answer button sits beside the link, not inside: a
	     button nested in an anchor is invalid, and the tap would race the
	     navigation. The link's press layer is not positioned on the link
	     but on the row, so a tap darkens the whole row, the button's
	     corner included; the button sits above it. The row lights up on
	     hover, unless the pointer is on the button, which shows its own. -->
	{#if conflicts.length > 0}
		<div class="space-y-3">
			<h2 class="font-semibold">{m.eventDetail_scheduleOverlaps()}</h2>
			<ul class="overflow-hidden rounded-container border border-surface-200-800 divide-y divide-surface-200-800">
				{#each conflicts as conflict (conflict.event_id)}
					{@const overlap = conflict.type === 'overlap'}
					<li class="relative flex items-center gap-1 pr-2 transition-colors hover:not-has-[.button-press:hover]:bg-surface-100-900" data-conflict={conflict.type}>
						<a
							href="/fanfare/{conflict.fanfare_slug}/events/{conflict.event_id}"
							class="flex min-h-14 min-w-0 flex-1 items-center gap-3 py-2 pl-4 pr-1 row-press focus-visible:outline-offset-[-2px]"
						>
							<BandAvatar logo={conflict.fanfare_logo} name={conflict.fanfare_name} size={40} />
							<span class="min-w-0 flex-1">
								<span class="flex items-center gap-1.5 text-xs font-semibold {overlap ? 'text-error-700-300' : 'text-warning-700-300'}">
									{#if overlap}
										<Clock size={14} strokeWidth={2.5} aria-hidden="true" />
									{:else}
										<CalendarDays size={14} strokeWidth={2.5} aria-hidden="true" />
									{/if}
									{overlap ? m.events_conflictOverlap() : m.events_conflictSameDay()}
									<EventStatusTag status={conflict.confirmation_status} />
								</span>
								<span class="block truncate text-sm font-medium">{eventRefLabel(conflict)}</span>
								<span class="block truncate text-xs text-surface-600-400">{formatEventSpan(conflict)} · {conflict.fanfare_name}</span>
							</span>
						</a>
						<!-- Above the press layer, which covers the whole row. -->
						<div class="relative z-[1]">
							<AttendanceCycleButton
								currentStatus={conflict.my_status === 'NOT_ANSWERED' ? null : conflict.my_status}
								fanfareSlug={conflict.fanfare_slug}
								eventId={conflict.event_id}
								eventName={eventRefLabel(conflict)}
								onStatusChange={(status) => setConflictStatus(conflict.event_id, status)}
								readonly={isOver(conflict)}
							/>
						</div>
					</li>
				{/each}
			</ul>
		</div>
	{/if}

	{#if open}
		<!-- Keyed on the event so a swipe builds fresh nodes. Reused nodes let
		     `transition-colors` interpolate the previous event's answer into this
		     one, which reads as a 150ms flash of the wrong status; a click inside
		     the page keeps the same nodes, and keeps its transition. -->
		{#key event.id}
			<!-- How I come: my answer, the instrument I play and a comment. The
			     instrument and the comment refine an answer, so they show once there
			     is one. -->
			<div class="space-y-3">
				<h2 class="font-semibold">{m.eventDetail_myResponse()}</h2>
				<AttendanceChoice value={myShownStatus} onchange={setStatus} />
				{#if myShownStatus && myShownStatus !== 'NOT_ANSWERED'}
					{#if myShownStatus === 'PRESENT' || myShownStatus === 'MAYBE'}
						<!-- The instrument I play, as a row like those at the top of the
						     page: no label above it, the icon says what it is, and the
						     label is read with the value. Most people always play the
						     same one, so the list opens in a sheet, or a menu under the
						     row on a wide window. -->
						<div class="-mx-3">
							<button
								bind:this={instrumentButton}
								type="button"
								aria-haspopup="dialog"
								aria-expanded={instrumentSheetOpen}
								aria-labelledby="{uid}-instrument-label {uid}-instrument-value"
								onclick={() => { instrumentSheetOpen = true; }}
								class={HEADER_ROW}
							>
								<InstrumentIcon kind={chosenInstrument?.kind ?? null} size={24} class="shrink-0 text-surface-600-400" />
								<span class="min-w-0 flex-1">
									<span id="{uid}-instrument-label" class="sr-only">{m.eventDetail_myInstrument()}</span>
									<span id="{uid}-instrument-value" class="block truncate">{chosenInstrument ? instrumentKindLabel(chosenInstrument.kind) : m.common_noInstrument()}</span>
								</span>
								<span class={HEADER_ACTION}><ChevronDown size={20} aria-hidden="true" /></span>
							</button>
						</div>
						<!-- Not in the swipe previews, which never open it. -->
						{#if !preview}
							<InstrumentSheet
								bind:open={instrumentSheetOpen}
								title={m.eventDetail_myInstrument()}
								instruments={data.instruments}
								value={selectedInstrumentId}
								mine={data.musician.primary_instrument_id}
								onpick={(id) => void pickInstrument(id)}
								anchor={() => instrumentButton ?? null}
							/>
						{/if}
					{/if}
					{#if event.meal_provided && (myShownStatus === 'PRESENT' || myShownStatus === 'MAYBE')}
						<!-- A meal is provided: the row says so, and gives my diet,
						     which counts in the meals. Unset, it asks for it. The diet
						     belongs to the profile, so the menu says it holds for every
						     meal. -->
						<div class="-mx-3">
							<button
								bind:this={dietButton}
								use:writeGuard
								type="button"
								aria-haspopup="dialog"
								aria-expanded={dietMenuOpen}
								onclick={() => { dietMenuOpen = true; }}
								class={HEADER_ROW}
								data-my-diet
							>
								<MyDietIcon size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
								<span class="min-w-0 flex-1">
									<span class="block">{m.event_mealProvided()}</span>
									<span class="block text-sm {myDiet ? 'text-surface-600-400' : 'text-warning-700-300'}">
										{myDiet ? dietLabel(myDiet) : m.eventDetail_giveDiet()}
									</span>
								</span>
								<span class={HEADER_ACTION}><ChevronDown size={20} aria-hidden="true" /></span>
							</button>
							{#if !preview}
								<PickerSheet
									bind:open={dietMenuOpen}
									title={m.eventDetail_dietMenuTitle()}
									groups={DIET_CHOICES}
									value={myDiet ?? ''}
									itemId={(choice) => choice.id}
									itemLabel={(choice) => choice.label}
									noSearch
									onpick={(diet) => void pickDiet(diet)}
									anchor={() => dietButton ?? null}
								>
									{#snippet item(choice)}
										{@const Icon = DIET_ICONS[choice.id as Diet]}
										<span class="flex items-center gap-3">
											<Icon size={20} class="shrink-0 text-surface-600-400" aria-hidden="true" />
											{choice.label}
										</span>
									{/snippet}
								</PickerSheet>
							{/if}
						</div>
					{/if}
					<div class="-mx-3">
						{#if commentEditing}
							<!-- The same geometry as the row it replaces, so nothing moves on
							     a tap: same height, the text at the same place and size, a
							     disc at the end. An underline says the text is being typed.
							     Grows with its text where the browser can, so a long comment
							     reads whole. Enter saves, as in a one-line field: the
							     keyboard's key says "done". -->
							<div class="flex min-h-14 items-center gap-4 px-3 py-1">
								<MessageSquare size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
								<label class="min-w-0 flex-1">
									<span class="sr-only">{m.eventDetail_comment()}</span>
									<textarea
										bind:this={commentField}
										class="block w-full resize-none border-0 border-b-2 border-primary-500 bg-transparent px-0 py-2.5 leading-6 [field-sizing:content] focus:outline-none focus:ring-0"
										rows="1"
										enterkeyhint="done"
										aria-describedby={commentError ? `${uid}-comment-error` : undefined}
										bind:value={myComment}
										onfocus={() => { commentOpenFor = event.id; }}
										onblur={leaveComment}
										onkeydown={(e) => {
											// Not while an input method composes: its Enter picks
											// the characters (Safari only says so by keyCode 229).
											if (e.key === 'Enter' && !e.shiftKey && !e.isComposing && e.keyCode !== 229) {
												e.preventDefault();
												(e.target as HTMLTextAreaElement).blur();
											}
										}}
									></textarea>
								</label>
								<!-- Leaving the field saves: the button only leaves it. It keeps
								     the focus from moving to itself first, so the comment is saved
								     once, by the field. -->
								<button
									type="button"
									class="relative touch-target {HEADER_ACTION} button-press"
									onmousedown={(e) => e.preventDefault()}
									onclick={() => commentField?.blur()}
								>
									<Check size={20} aria-hidden="true" />
									<span class="sr-only">{m.eventDetail_saveComment()}</span>
								</button>
							</div>
						{:else if myComment.trim()}
							<!-- The comment as a row: a tap edits it. -->
							<button type="button" class={HEADER_ROW} onclick={openComment} data-my-comment>
								<MessageSquare size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
								<span class="min-w-0 flex-1 whitespace-pre-line leading-6 line-clamp-3">{myComment}</span>
								<span class={HEADER_ACTION}>
									<Pencil size={18} aria-hidden="true" />
									<span class="sr-only">{m.eventDetail_editComment()}</span>
								</span>
							</button>
						{:else}
							<!-- Most answers carry no comment: an empty field under each
							     one would read as a box to fill in. -->
							<button type="button" class={HEADER_ROW} onclick={openComment}>
								<MessageSquare size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
								<span class="min-w-0 flex-1 text-surface-600-400">{m.eventDetail_addComment()}</span>
								<span class={HEADER_ACTION}><Plus size={20} aria-hidden="true" /></span>
							</button>
						{/if}
					</div>
					<!-- As on the edit pages: a save that goes through shows nothing,
					     one that fails says so under its field. -->
					{#if commentError}
						<p id="{uid}-comment-error" class="flex flex-wrap items-center gap-x-2 text-xs text-error-600-400" role="alert">
							<span>{commentError}</span>
							<!-- Keeps the focus in the field: leaving it would save once more. -->
							<button type="button" class="relative inline-flex min-h-12 items-center rounded-full px-3 text-sm font-semibold text-primary-800-200 button-press" onmousedown={(e) => e.preventDefault()} onclick={saveComment}>{m.autosave_retry()}</button>
						</p>
					{/if}
				{/if}
			</div>
		{/key}
	{/if}

	<!-- What to know before going: the notes, then the files they refer to
	     (the poster, the running order, the map). Under my answer: answering
	     is the first thing to do, and the notes are read once. -->
	{#if event.private_notes || event.notes || attachments.length > 0}
		<div class="space-y-3">
			<h2 class="font-semibold">{m.eventDetail_infos()}</h2>
			<!-- Keyed on the event: a swipe folds long notes again. -->
			{#key event.id}
				<!-- Ahead of the public notes, and filled with a lock, because the
				     difference that matters is who reads it: whoever writes a phone
				     number here has to see at a glance that the band at large will not
				     get it. The server already withholds the field, so this only
				     decides the look. -->
				{#if event.private_notes}
					<NoteCard
						title={m.eventDetail_privateNotes()}
						readers={m.eventDetail_privateNotesReaders()}
						icon={Lock}
						filled
						remember={{ note: `${event.id}:private`, text: event.private_notes }}
					>
						<Markdown content={event.private_notes} class="text-sm" />
					</NoteCard>
				{/if}
				{#if event.notes}
					<NoteCard
						title={m.eventDetail_notes()}
						icon={FileText}
						remember={{ note: `${event.id}:public`, text: event.notes }}
					>
						<Markdown content={event.notes} class="text-sm" />
					</NoteCard>
				{/if}
			{/key}
		<!-- Straight after the notes, because that is what they are: the poster, the
		     running order, the map the notes refer to. The answer below is pushed
		     down by however much they weigh — a PDF or a full-width photo can be a
		     screenful on its own. -->
		<!-- No heading: a row of thumbnails under the notes reads as belonging to
		     them, which is the point of putting it there. -->
		{#if attachments.length > 0}
			<AttachmentGrid {attachments} viewerTitle={eventLabel(event)} />
		{/if}
		</div>
	{/if}

	{#if setlists.length > 0}
		<div class="space-y-3">
			<h2 class="font-semibold">{m.setlists_heading()}</h2>
			<!-- As in the library: the row opens the setlist, the round button
			     beside it reads it full-screen. -->
			<ul class="overflow-hidden rounded-container border border-surface-200-800 divide-y divide-surface-200-800">
				{#each setlists as sl (sl.id)}
					{@const playHref = sl.first_piece_id ? setlistLink(sl, true) : null}
					<li class="relative">
						<a
							href={setlistLink(sl)}
							class="relative flex min-h-14 items-center gap-4 py-2 pl-4 row-press transition-colors hover:bg-surface-100-900 focus-visible:outline-offset-[-2px] {playHref ? 'pr-14' : 'pr-4'}"
						>
							<ListMusic size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
							<span class="min-w-0 flex-1">
								<span class="block font-medium line-clamp-1">{sl.name}</span>
								<span class="block text-sm text-surface-600-400">{tunesLine(sl.tune_count, setlistLength(sl))}</span>
							</span>
						</a>
						{#if playHref}
							<PlayLink href={playHref} name={sl.name} />
						{/if}
					</li>
				{/each}
			</ul>
		</div>
	{/if}

</section>

<!-- The same right as the header's edit action: an organizer off the board
     edits their event too. -->
{#if !preview && canEdit}
	<Fab href="/fanfare/{data.fanfare.slug}/events/{event.id}/edit" label={m.common_edit()}>
		{#snippet icon()}
			<Pencil size={24} />
		{/snippet}
	</Fab>
{/if}

<!-- Apart from the row that opens it, which goes once the event is published:
     the dialog must still close then. -->
{#if data.musician.is_board && !preview}
	<ConfirmDialog
		bind:open={publishOpen}
		title={m.eventDetail_publishTitle()}
		description={isPast ? m.eventDetail_publishConfirmOver() : m.eventDetail_publishConfirm()}
		confirmLabel={m.eventDetail_publish()}
		confirmClass="btn preset-filled-primary-500"
		onConfirm={publish}
	/>
{/if}
