<script lang="ts">
import {
    Archive,
    Check,
    Clock,
    FileText,
    ListMusic,
    ListPlus,
    Lock,
    Paperclip,
    Play,
    Trash2,
    X,
} from '@lucide/svelte';
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import { untrack } from 'svelte';
import { flip } from 'svelte/animate';
import { type DndEvent, dragHandleZone, TRIGGERS } from 'svelte-dnd-action';
import { verticalDragAxis } from '#lib/actions/verticalDragAxis.ts';
import { apiFetch } from '#lib/api.ts';
import type { Attachment } from '#lib/attachments.ts';
import { AutoSaver, refusal, type SaveBatch } from '#lib/autosave.svelte.ts';
import AutoSaveStatus from '#lib/components/AutoSaveStatus.svelte';
import Avatar from '#lib/components/Avatar.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import DragHandle from '#lib/components/DragHandle.svelte';
import EventGroupField from '#lib/components/EventGroupField.svelte';
import EventTypeField from '#lib/components/EventTypeField.svelte';
import FieldSaveState from '#lib/components/FieldSaveState.svelte';
import FileDropzone from '#lib/components/FileDropzone.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import OrganizerChip from '#lib/components/OrganizerChip.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PickerField from '#lib/components/PickerField.svelte';
import PickerSheet from '#lib/components/PickerSheet.svelte';
import RichTextArea from '#lib/components/RichTextArea.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import {
    type DateInputs,
    dateInputs,
    datesPayload,
    followStart,
    lastRestoreDay,
    toDayInputs,
    toTimeInputs,
} from '#lib/eventDates.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import { uploadForm, writeDelete, writeJson } from '#lib/mutations/write.ts';
import { setlistTuneHref } from '#lib/nav.ts';
import { writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { refreshEventGroups } from '#lib/queries/event-groups.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { setlistsOptions } from '#lib/queries/setlists.ts';
import {
    ApiError,
    apiQuery,
    family,
    followUp,
    invalidateSection,
} from '#lib/query.ts';
import { badges } from '#lib/stores/badges.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { offline } from '#lib/stores/network.ts';
import { toaster } from '#lib/toast.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let { data } = $props();

let name = $state('');
let startDate = $state('');
let endDate = $state('');
let allDay = $state(false);
// The times the event had before the switch was turned on, put back when it
// is turned off while the page is open.
let timesBeforeAllDay: DateInputs | null = null;

/** Turn the event into an all-day one or back, keeping its days. The switch
 *  and both dates are saved together, as the server checks them together. */
function setAllDay(on: boolean) {
    const inputs = { start: startDate, end: endDate };
    if (on) timesBeforeAllDay = inputs;
    const next = on
        ? toDayInputs(inputs)
        : toTimeInputs(inputs, timesBeforeAllDay);
    startDate = next.start;
    endDate = next.end;
    allDay = on;
}

/** A last day that is not after the first one leaves a single day: the
 *  field shows what is saved. */
function dropPassedLastDay() {
    if (endDate && endDate <= startDate) endDate = '';
}

// The start field's value when it took the focus. A timed end moves as much
// as the start, so the event keeps its length.
let startBefore = '';

/** Keep the start before it changes. One cleared earlier keeps the last start
 *  to move from. */
function keepStart() {
    if (startDate) startBefore = startDate;
}

// Whether the end was typed while there was no start. The next start leaves it
// as typed, until its field is left: a date typed on a keyboard changes at
// each digit.
let endTypedFirst = false;

/** Note an end typed before the start. */
function keepTypedEnd() {
    if (!startDate) endTypedFirst = endDate !== '';
}

/** Let the end move with the start again. */
function leaveStart() {
    if (startDate) endTypedFirst = false;
}

/** Move the end of a timed event with its start. A start cleared on the way,
 *  as while a date is typed, keeps the last one to move from. */
function moveEndWithStart() {
    if (!endTypedFirst) endDate = followStart(startBefore, startDate, endDate);
    if (startDate) startBefore = startDate;
}
let location = $state('');
let notes = $state('');
let privateNotes = $state('');
let eventType = $state('');
// Whether the event is on the band's public calendar. Set apart from the type
// here: an event that exists keeps the choice made for it.
let isPublic = $state(false);
let mealProvided = $state(false);
let confirmationStatus = $state('PENDING');
let isDraft = $state(false);
let organizerIds: string[] = $state([]);
// The festival, weekend or tour the event is part of. The board's alone.
let groupId: string | null = $state(null);
// Same key as the members master, so the roster is fetched once per band and an
// invite refreshes this picker too.
const musiciansQuery = createQuery(() =>
    musiciansOptions(page.params.slug as string),
);
const allMusicians = $derived(
    (musiciansQuery.data ?? []).filter((mu) => !mu.has_left && !mu.is_pending),
);
// Board first: naming a peer is the common case, and the roster arrives
// alphabetical inside each group.
const organizerGroups = $derived([
    {
        label: m.fanfare_board(),
        items: allMusicians.filter((mu) => mu.is_board),
    },
    {
        label: m.fanfare_navMembers(),
        items: allMusicians.filter((mu) => !mu.is_board),
    },
]);

function toggleOrganizer(id: string) {
    organizerIds = organizerIds.includes(id)
        ? organizerIds.filter((cid) => cid !== id)
        : [...organizerIds, id];
}

interface AttachedSetlist {
    id: string;
    name: string;
    tune_count: number;
    first_piece_id: string | null;
}
let setlists: AttachedSetlist[] = $state([]);
let choosingSetlists = $state(false);

// The band's setlists, for the sheet. Loaded with the page rather than when
// the sheet opens: the sheet would open on an empty list. Same key as the
// SetlistList master, so a setlist mutation refreshes both.
const bandSetlists = createQuery(() =>
    setlistsOptions(page.params.slug as string),
);

/** Play: the setlist's first tune, straight in the full-screen reader. */
function playHref(setlistId: string, pieceId: string): string {
    return setlistTuneHref({
        isAll: false,
        slug: data.fanfare.slug,
        pieceId,
        setlistId,
        position: 0,
        read: true,
    });
}

let attachments: Attachment[] = $state([]);
const attachmentUpload = new UploadTracker();
let showAttachmentDeleteDialog = $state(false);
let attachmentToDelete = $state<string | null>(null);

const maxAttachmentSize = $derived(
    (data.fanfare as { max_attachment_size?: number }).max_attachment_size ??
        10_485_760,
);

// Event-lifecycle colours + glyphs mirror EventStatusDot (the source of truth):
// night blue (tinted to confirm, solid confirmed) + neutral, never the
// success/warning/error triad reserved for attendance. Keep these in sync with
// EventStatusDot.
const confirmationButtons = $derived(
    [
        {
            value: 'PENDING',
            label: m.events_toConfirm(),
            icon: Clock,
            selected:
                'border-secondary-500/50 bg-secondary-100-900 text-secondary-700-300',
        },
        {
            value: 'CONFIRMED',
            label: m.events_confirmed(),
            icon: Check,
            selected:
                'border-secondary-800-200 bg-secondary-500/15 text-secondary-800-200',
        },
        {
            value: 'CANCELLED',
            label: m.events_cancelled(),
            icon: X,
            selected:
                'border-surface-500 bg-surface-500/10 text-surface-600-400',
        },
        // The board deletes a draft it drops: nobody has to hear of it.
    ].filter((choice) => !isDraft || choice.value !== 'CANCELLED'),
);

/** Whether the event is on its way, and why it did not come when it failed. */
let loading = $state(true);
let failure = $state<{ status?: number } | null>(null);

/** Load the event from the server, never from a cache: saving a form filled
 *  from an old copy would undo the changes made since. Board members and the
 *  event's organizers reach the form; the latter stop short of naming their
 *  peers and of deleting the event. */
async function loadEvent(slug: string, eventId: string) {
    loading = true;
    failure = null;
    // biome-ignore lint/suspicious/noExplicitAny: raw event detail payload
    let result: any;
    try {
        result = await apiQuery(`/api/fanfare/${slug}/events/${eventId}`);
    } catch (e) {
        // Another event opened meanwhile.
        if (eventId !== page.params.eventId) return;
        const status = e instanceof ApiError ? e.status : undefined;
        if (status === 403 || status === 404) {
            goto(`/fanfare/${slug}/events`, { replace: true });
            return;
        }
        failure = { status };
        loading = false;
        return;
    }
    if (eventId !== page.params.eventId) return;
    if (!result.can_edit) {
        // Nothing on this page would save: the API refuses every write on it.
        // replace so the back gesture doesn't land here again.
        goto(`/fanfare/${slug}/events/${eventId}`, { replace: true });
        return;
    }
    seed(result);
    loading = false;
}

/** Fill the form from the event. */
// biome-ignore lint/suspicious/noExplicitAny: raw event detail payload
function seed(result: any) {
    const ev = result.event;
    name = ev.name ?? '';
    ({ start: startDate, end: endDate } = dateInputs(ev));
    allDay = ev.all_day;
    location = ev.location ?? '';
    notes = ev.notes ?? '';
    privateNotes = ev.private_notes ?? '';
    eventType = ev.event_type ?? '';
    isPublic = ev.is_public ?? false;
    mealProvided = ev.meal_provided ?? false;
    confirmationStatus = ev.confirmation_status;
    isDraft = ev.is_draft ?? false;
    groupId = ev.group?.id ?? null;
    organizerIds = (result.organizers as { musician_id: string }[]).map(
        (c) => c.musician_id,
    );
    setlists = result.setlists ?? [];
    attachments = result.attachments ?? [];
    saved = current();
    lastDiscrete = discreteState();
}

/** The form's fields as the API names them, with the value each would send. */
function current(): Record<string, unknown> {
    return {
        confirmation_status: confirmationStatus,
        name: name.trim() || null,
        all_day: allDay,
        start_date: startDate,
        // The start's value means no end, which is what is saved.
        end_date: endDate && endDate !== startDate ? endDate : null,
        location: location || null,
        // Sending the field at all is what the API refuses off the board, even
        // unchanged, so it is only compared for the board.
        ...(data.musician.is_board
            ? { organizer_ids: [...organizerIds].sort(), group_id: groupId }
            : {}),
        event_type: eventType || null,
        is_public: isPublic,
        meal_provided: mealProvided,
        private_notes: privateNotes || null,
        notes: notes || null,
    };
}

/** What the server holds, as last sent; null until the event has loaded, so
 *  a page that failed to load holds nothing to save. Setlists and attachments
 *  save on their own. */
let saved = $state.raw<Record<string, unknown> | null>(null);

/** The fields that differ from the server, in page order, with their value.
 *  Derived once per change, though every field's state reads it. */
const pending = $derived.by(() => {
    if (!saved) return {};
    const baseline = saved;
    const changed: Record<string, string> = {};
    for (const [field, value] of Object.entries(current())) {
        const sent = JSON.stringify(value);
        if (sent !== JSON.stringify(baseline[field])) changed[field] = sent;
    }
    return changed;
});

/** The fields saved together, that wait for a start. */
const DATE_FIELDS = ['all_day', 'start_date', 'end_date'];

/** Build the save of what can be sent now. */
function prepare(include: (field: string) => boolean): SaveBatch | null {
    const fields = Object.keys(pending).filter(
        (field) =>
            include(field) &&
            (startDate !== '' || !DATE_FIELDS.includes(field)),
    );
    if (fields.length === 0) return null;
    const values = current();
    const body: Record<string, unknown> = {};
    for (const field of fields) body[field] = values[field];
    if ('start_date' in body || 'end_date' in body) {
        const dates = datesPayload({ start: startDate, end: endDate }, allDay);
        if ('start_date' in body) body.start_date = dates.start_date;
        if ('end_date' in body) body.end_date = dates.end_date;
    }
    return {
        fields,
        run: async () => {
            const response = await apiFetch(
                `/api/fanfare/${page.params.slug}/events/${page.params.eventId}`,
                {
                    method: 'PATCH',
                    headers: { 'Content-Type': 'application/json' },
                    body: JSON.stringify(body),
                },
            );
            if (!response.ok) return refusal(response);
            // Each field sets a value, so sending one again is harmless: what
            // was sent is what the server now holds.
            const next = { ...saved };
            for (const field of fields) next[field] = values[field];
            saved = next;
            invalidateSection('events', 'event');
            // A group's page shows the name, the dates and the status of its
            // events, and the group they left.
            if (fields.includes('group_id') || groupId) refreshEventGroups();
            // The menu's count of events to answer leaves out cancelled ones.
            if (fields.includes('confirmation_status')) badges.refresh();
            return null;
        },
    };
}

const saver = new AutoSaver({ prepare, pending: () => pending });

/** The controls that save as soon as they change: the status, the type, the
 *  organizers and the all-day switch. Text and dates save when their field is
 *  left, so nothing half-typed is sent. */
function discreteState(): string {
    return JSON.stringify([
        confirmationStatus,
        eventType,
        [...organizerIds].sort(),
        groupId,
        allDay,
        isPublic,
        mealProvided,
    ]);
}

let lastDiscrete = '';

// Again when SvelteKit keeps this page to open another event.
$effect(() => {
    const { slug, eventId } = page.params;
    untrack(() => loadEvent(slug as string, eventId as string));
});

/** Why the new group was not made, until another one is. */
let groupError = $state<string | null>(null);

/** Put the event in a new group, made at once under this name. */
async function createGroup(groupName: string) {
    if (writesBlocked()) return;
    try {
        const updated = await writeJson<{ group: { id: string } | null }>(
            'PATCH',
            `/api/fanfare/${page.params.slug}/events/${page.params.eventId}`,
            { new_group_name: groupName },
        );
        groupError = null;
        groupId = updated.group?.id ?? null;
        saved = { ...saved, group_id: groupId };
        lastDiscrete = discreteState();
        invalidateSection('events', 'event');
        refreshEventGroups();
    } catch (err) {
        groupError = writeErrorMessage(err, m.autosave_notSaved);
    }
}
$effect(() => {
    const discrete = discreteState();
    if (lastDiscrete === '' || discrete === lastDiscrete) return;
    lastDiscrete = discrete;
    untrack(() => saver.save());
});

/** The path of this event's attached setlists. */
function setlistsPath(): string {
    return `/api/fanfare/${page.params.slug}/events/${page.params.eventId}/setlists`;
}

// The setlist writes change the list on screen at once, and go to the server
// one after the other, in the order of the taps: a quick tap and untap of the
// same row must reach it in that order, and a new order must not reach it
// before a setlist it lists. Once the last one is done, the list is reloaded
// from the server, which also fixes what a refused write left on screen.
// Reloading after each one would hold the next behind it.
const setlistWritesScope = $derived(`event-setlists-${page.params.eventId}`);
let setlistWrites = 0;

/** Count a setlist write that starts. */
function startSetlistWrite() {
    setlistWrites += 1;
}

/** Count a setlist write that is done, and reload the list after the last. */
async function endSetlistWrite() {
    setlistWrites -= 1;
    if (setlistWrites > 0) return;
    const response = await apiFetch(
        `/api/fanfare/${page.params.slug}/events/${page.params.eventId}`,
    ).catch(() => null);
    if (!response?.ok) return;
    const result = await response.json();
    // A tap made during the reload has changed the list since.
    if (setlistWrites === 0) setlists = result.setlists ?? [];
}

const chosenSetlistIds = $derived(setlists.map((sl) => sl.id));

/** The setlists the event had when the sheet opened. */
let attachedAtOpen = $state.raw<string[]>([]);

/** Open the sheet that picks the event's setlists. */
function chooseSetlists() {
    attachedAtOpen = chosenSetlistIds;
    choosingSetlists = true;
}

/** The setlists the sheet offers: the active ones, and the inactive ones the
 *  event had when it opened, so they can be taken off and put back. A row
 *  cached before the field existed counts as active. */
const offeredSetlists = $derived(
    (bandSetlists.data ?? []).filter(
        (sl) => sl.is_active !== false || attachedAtOpen.includes(sl.id),
    ),
);

// The setlists list counts the events of each setlist, and the event detail
// lists its attached setlists.
const setlistChangeMutation = createMutation(() => ({
    mutationFn: (change: { setlistId: string; attach: boolean }) =>
        change.attach
            ? writeJson('POST', setlistsPath(), {
                  setlist_id: change.setlistId,
              })
            : writeDelete(`${setlistsPath()}/${change.setlistId}`),
    scope: { id: setlistWritesScope },
    meta: { invalidates: [family('setlists'), family('event')] },
    onError: (err: Error, change) => {
        toaster.error({
            description: writeErrorMessage(
                err,
                change.attach
                    ? m.setlists_failedToAttach
                    : m.setlists_failedToDetach,
            ),
        });
    },
    onSettled: () => followUp(endSetlistWrite()),
}));

/** Attach the setlist at the end, or detach it. Detaching asks for no
 *  confirmation: it deletes nothing. Ticking it again brings it back, at the
 *  end of the list. */
function toggleSetlist(setlistId: string) {
    if (writesBlocked()) return;
    const attach = !chosenSetlistIds.includes(setlistId);
    if (attach) {
        const chosen = bandSetlists.data?.find((sl) => sl.id === setlistId);
        if (!chosen) return;
        // Its first tune is only known once the list is reloaded: the play
        // button shows up then.
        setlists = [
            ...setlists,
            {
                id: chosen.id,
                name: chosen.name,
                tune_count: chosen.tune_count,
                first_piece_id: null,
            },
        ];
    } else {
        setlists = setlists.filter((sl) => sl.id !== setlistId);
    }
    startSetlistWrite();
    setlistChangeMutation.mutate({ setlistId, attach });
}

/** Detach a setlist from its card. */
function detachSetlist(setlistId: string) {
    if (chosenSetlistIds.includes(setlistId)) toggleSetlist(setlistId);
}

// The event detail shows the attached setlists in this order.
const setlistOrderMutation = createMutation(() => ({
    mutationFn: (order: AttachedSetlist[]) =>
        writeJson('PATCH', setlistsPath(), {
            setlist_ids: order.map((sl) => sl.id),
        }),
    scope: { id: setlistWritesScope },
    meta: { invalidates: [family('event')] },
    onError: () => {
        toaster.error({ description: m.setlists_failedToReorderSetlists() });
    },
    onSettled: () => followUp(endSetlistWrite()),
}));

// --- Reorder attached setlists (drag & drop) ---
// Snapshot the pre-drag order (taken on the first consider) so a rejected
// reorder rolls back instead of leaving the list out of sync with the server.
let setlistOrderBeforeDrag: AttachedSetlist[] | null = null;
function handleSetlistConsider(e: CustomEvent<DndEvent<AttachedSetlist>>) {
    // A keyboard drop ends with a consider and no finalize: the drag is over.
    if (e.detail.info.trigger === TRIGGERS.DRAG_STOPPED) {
        setlistOrderBeforeDrag = null;
    } else if (setlistOrderBeforeDrag === null) {
        setlistOrderBeforeDrag = [...setlists];
    }
    setlists = e.detail.items;
}
/** Save the order the drop left. */
function handleSetlistFinalize(e: CustomEvent<{ items: AttachedSetlist[] }>) {
    const previous = setlistOrderBeforeDrag;
    setlistOrderBeforeDrag = null;
    // Dropping already moved the row on screen (the consider handler), so a
    // refused reorder has to be put back — the same rollback a failed request
    // does.
    if (writesBlocked()) {
        if (previous) setlists = previous;
        return;
    }
    setlists = e.detail.items;
    startSetlistWrite();
    setlistOrderMutation.mutate(setlists);
}

// --- Attachments (immediate upload/delete/reorder) ---
async function reloadAttachments() {
    const response = await apiFetch(
        `/api/fanfare/${page.params.slug}/events/${page.params.eventId}`,
    );
    if (!response.ok) return;
    const result = await response.json();
    attachments = result.attachments ?? [];
}

/** The path of this event's attachments. */
function attachmentsPath(): string {
    return `/api/fanfare/${page.params.slug}/events/${page.params.eventId}/attachments`;
}

// The event detail shows the attachments.
const uploadMutation = createMutation(() => ({
    mutationFn: (form: FormData) =>
        uploadForm(attachmentsPath(), form, attachmentUpload),
    meta: { invalidates: [family('event')] },
    onSuccess: () => followUp(reloadAttachments()),
    onError: (err: Error) => {
        toaster.error({
            description: writeErrorMessage(err, m.events_uploadError),
        });
    },
}));

const deleteAttachmentMutation = createMutation(() => ({
    mutationFn: (attachmentId: string) =>
        writeDelete(`${attachmentsPath()}/${attachmentId}`),
    meta: { invalidates: [family('event')] },
    onSuccess: () => followUp(reloadAttachments()),
}));

const attachmentOrderMutation = createMutation(() => ({
    mutationFn: (order: Attachment[]) =>
        writeJson('PATCH', attachmentsPath(), {
            attachment_ids: order.map((a) => a.id),
        }),
    meta: { invalidates: [family('event')] },
    // As for the setlists, a refused order reloads the server's.
    onError: () => {
        toaster.error({ description: m.events_failedToReorderAttachments() });
        void reloadAttachments().catch(() => {});
    },
}));

/** Upload files picked or dropped onto the attachments. */
function uploadAttachmentFiles(newFiles: File[]) {
    if (writesBlocked()) return;
    if (newFiles.length === 0) return;
    const form = new FormData();
    for (const file of newFiles) form.append('files', file);
    uploadMutation.mutate(form);
}

function requestDeleteAttachment(attachmentId: string) {
    attachmentToDelete = attachmentId;
    showAttachmentDeleteDialog = true;
}

/** Delete the attachment the dialog asked about. */
/** Delete the attachment picked. Resolves to why it failed, for the dialog. */
async function confirmDeleteAttachment(): Promise<string | undefined> {
    if (writesBlocked()) return;
    if (!attachmentToDelete) return;
    try {
        await deleteAttachmentMutation.mutateAsync(attachmentToDelete);
    } catch (err) {
        return writeErrorMessage(err, m.events_failedToDeleteAttachment);
    }
    attachmentToDelete = null;
}

// Snapshot the pre-drag order (taken on the first consider) so a rejected
// reorder rolls back instead of leaving the list out of sync with the server.
let attachmentOrderBeforeDrag: Attachment[] | null = null;
function handleAttachmentConsider(e: CustomEvent<DndEvent<Attachment>>) {
    // A keyboard drop ends with a consider and no finalize: the drag is over.
    if (e.detail.info.trigger === TRIGGERS.DRAG_STOPPED) {
        attachmentOrderBeforeDrag = null;
    } else if (attachmentOrderBeforeDrag === null) {
        attachmentOrderBeforeDrag = [...attachments];
    }
    attachments = e.detail.items;
}
/** Save the order the drop left. */
function handleAttachmentFinalize(e: CustomEvent<{ items: Attachment[] }>) {
    const previous = attachmentOrderBeforeDrag;
    attachmentOrderBeforeDrag = null;
    // Dropping already moved the row on screen (the consider handler), so a
    // refused reorder has to be put back — the same rollback a failed request
    // does.
    if (writesBlocked()) {
        if (previous) attachments = previous;
        return;
    }
    attachments = e.detail.items;
    attachmentOrderMutation.mutate(attachments);
}

// --- Delete ---
let showDeleteDialog = $state(false);

const headerActions: HeaderAction[] = $derived(
    data.musician.is_board
        ? [
              {
                  icon: Trash2,
                  label: m.events_delete(),
                  onclick: () => {
                      showDeleteDialog = true;
                  },
              },
          ]
        : [],
);

const deleteMutation = createMutation(() => ({
    mutationFn: () =>
        writeDelete(
            `/api/fanfare/${page.params.slug}/events/${page.params.eventId}`,
        ),
    // The event's claims stay, as claims with no event. Its group goes with
    // its last event.
    meta: {
        invalidates: [
            family('events'),
            family('event'),
            family('expenses'),
            family('expense'),
            family('eventGroups'),
            family('eventGroup'),
        ],
    },
    onSuccess: () => followUp(goto(`/fanfare/${page.params.slug}/events`)),
    // Not deleted: the page stays, guarded again.
    onError: () => saver.reclaim(),
}));

/** Delete the event and go back to the list. Resolves to why it failed, for
 *  the dialog. */
async function handleDelete(): Promise<string | undefined> {
    if (writesBlocked()) return;
    if (deleteMutation.isPending) return;
    saver.release();
    try {
        await deleteMutation.mutateAsync();
    } catch (err) {
        return writeErrorMessage(err, m.events_failedToDelete);
    }
}
</script>

<svelte:head>
	<title>{m.eventEdit_heading()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.eventEdit_heading()} actions={headerActions} backHref={`/fanfare/${data.fanfare.slug}/events/${page.params.eventId}`} />

{#if failure}
	<LoadFailure retry={() => loadEvent(page.params.slug as string, page.params.eventId as string)} status={failure.status} />
{:else if loading}
	<SkeletonList count={1} lines={6} />
{:else}
	<!-- No Save button: each change is saved on its own (see AutoSaver). If the
	     browser submits the form on Enter, that saves rather than reloads.
	     Offline, the whole form is read-only. -->
	<form
		aria-busy={saver.busy}
		onsubmit={(e) => {
			e.preventDefault();
			saver.save();
		}}
	>
		<fieldset disabled={$offline} class="space-y-6 min-w-0">
		<AutoSaveStatus {saver} />

		<div class="label">
			<span class="field-label">{m.eventEdit_status()}</span>
			<div class="flex justify-center gap-3">
				{#each confirmationButtons as btn}
					<button
						type="button"
						aria-pressed={confirmationStatus === btn.value}
						class="w-28 h-28 flex flex-col items-center justify-center gap-2 rounded-2xl border-2 font-semibold {confirmationStatus === btn.value ? btn.selected : 'border-surface-200-800 bg-surface-100-900 text-surface-400'}"
						onclick={() => { confirmationStatus = btn.value; }}
					>
						<btn.icon size={28} />
						<span class="text-sm">{btn.label}</span>
					</button>
				{/each}
			</div>
			<FieldSaveState {saver} field="confirmation_status" />
		</div>

		<div class="space-y-4">
			<div class="space-y-1">
				<label class="label">
					<span class="field-label">{m.eventEdit_name()}</span>
					<input
						type="text"
						bind:value={name}
						maxlength="200"
						class="input"
						aria-invalid={!!saver.errorFor('name')}
						aria-describedby="name-note"
						onblur={() => saver.save()}
					/>
				</label>
				<FieldSaveState {saver} field="name" id="name-note" />
			</div>

			{#if data.musician.is_board}
				<div class="space-y-1">
					<EventGroupField
						slug={page.params.slug as string}
						value={groupId}
						suggestedName={name}
						onpick={(id) => { groupId = id; }}
						oncreate={(groupName) => void createGroup(groupName)}
						describedby="group-note"
						editHref={groupId && `/fanfare/${data.fanfare.slug}/events/groups/${groupId}/edit`}
					/>
					{#if groupError}
						<p class="text-sm text-error-700-300" role="alert">{groupError}</p>
					{/if}
					<FieldSaveState {saver} field="group_id" id="group-note" />
				</div>
			{/if}

			<!-- Start and end read as one interval, so they pair up whenever there
			     is room for two. `auto-fit` and not a breakpoint: the width that
			     decides is the detail pane's, not the window's, and the two do not
			     grow together — the pane is *narrower* at 840px (nav rail + master
			     take 400px) than at 839px, where it spans the screen. The 15.5rem
			     floor is the control's intrinsic width (216px measured in Chrome,
			     fr-FR) plus room for locales that append AM/PM; below it Chrome
			     silently clips the minutes under the calendar icon. -->
			<div class="space-y-1">
				<Switch
					checked={allDay}
					onCheckedChange={(e) => setAllDay(e.checked)}
					class="flex items-center justify-between gap-3"
				>
					<Switch.Label class="text-sm">{m.events_allDay()}</Switch.Label>
					<Switch.Control>
						<Switch.Thumb />
					</Switch.Control>
					<Switch.HiddenInput />
				</Switch>
				<FieldSaveState {saver} field="all_day" />
			</div>
			<div class="grid gap-4 grid-cols-[repeat(auto-fit,minmax(15.5rem,1fr))]">
				<div class="min-w-0 space-y-1">
					<label class="label min-w-0">
						<span class="field-label">{allDay ? m.events_firstDay() : m.eventEdit_startDate()}</span>
						{#if allDay}
							<input
								type="date"
								bind:value={startDate}
								required
								class="input min-w-0"
								aria-invalid={startDate === '' || !!saver.errorFor('start_date')}
								aria-describedby="start-note"
								onchange={dropPassedLastDay}
								onblur={() => saver.save()}
							/>
						{:else}
							<input
								type="datetime-local"
								bind:value={startDate}
								required
								class="input min-w-0"
								aria-invalid={startDate === '' || !!saver.errorFor('start_date')}
								aria-describedby="start-note"
								onfocus={keepStart}
								onchange={moveEndWithStart}
								onblur={() => { leaveStart(); saver.save(); }}
							/>
						{/if}
					</label>
					{#if startDate === ''}
						<p id="start-note" class="text-xs text-error-600-400">{m.eventEdit_startRequired()}</p>
					{:else}
						<FieldSaveState {saver} field="start_date" id="start-note" />
					{/if}
				</div>

				<div class="min-w-0 space-y-1">
					<label class="label min-w-0">
						<span class="field-label">{allDay ? m.events_lastDay() : m.eventEdit_endDate()}</span>
						{#if allDay}
							<input
								type="date"
								bind:value={endDate}
								min={startDate}
								onchange={dropPassedLastDay}
								class="input min-w-0"
								aria-invalid={!!saver.errorFor('end_date')}
								aria-describedby="end-note last-day-hint"
								onblur={() => saver.save()}
							/>
						{:else}
							<input
								type="datetime-local"
								bind:value={endDate}
								min={startDate}
								oninput={keepTypedEnd}
								class="input min-w-0"
								aria-invalid={!!saver.errorFor('end_date')}
								aria-describedby="end-note end-hint"
								onblur={() => saver.save()}
							/>
						{/if}
					</label>
					{#if allDay}
						<p id="last-day-hint" class="text-xs text-surface-600-400">{m.events_lastDayHint()}</p>
					{:else}
						<p id="end-hint" class="text-xs text-surface-600-400">{m.events_endHint()}</p>
					{/if}
					<FieldSaveState {saver} field="end_date" id="end-note" />
				</div>
			</div>

			<div class="space-y-1">
				<label class="label">
					<span class="field-label">{m.eventEdit_location()}</span>
					<input
						type="text"
						bind:value={location}
						class="input"
						placeholder={m.eventEdit_locationPlaceholder()}
						aria-invalid={!!saver.errorFor('location')}
						aria-describedby="location-note"
						onblur={() => saver.save()}
					/>
				</label>
				<FieldSaveState {saver} field="location" id="location-note" />
			</div>


			<!-- Read-only off the board: an organizer who could name their peers
			     would spread the permission on their own, and could drop themselves
			     out of it mid-edit. The list still shows, it just doesn't change. -->
			{#if allMusicians.length > 0 && !data.musician.is_board && organizerIds.length > 0}
				<div class="space-y-2">
					<span class="field-label">{m.eventNew_organizers()}</span>
					<div class="flex flex-wrap gap-2">
						{#each organizerIds as id (id)}
							{@const musician = allMusicians.find((mu) => mu.id === id)}
							{#if musician}
								<OrganizerChip name={musician.user_name} avatar={musician.avatar} />
							{/if}
						{/each}
					</div>
				</div>
			{:else if allMusicians.length > 0 && data.musician.is_board}
				<div class="space-y-2">
					<PickerField
						label={m.eventNew_organizers()}
						title={m.eventNew_organizersPick()}
						groups={organizerGroups}
						value={organizerIds}
						multiple
						itemId={(mu) => mu.id}
						itemLabel={(mu) => mu.user_name}
						onpick={toggleOrganizer}
					>
						{#snippet item(mu)}
							<span class="flex items-center gap-3">
								<Avatar avatar={mu.avatar} name={mu.user_name} size="sm" />
								<span class="truncate text-sm">{mu.user_name}</span>
							</span>
						{/snippet}
						{#snippet chip(mu)}
							<OrganizerChip
								name={mu.user_name}
								avatar={mu.avatar}
								onremove={() => { organizerIds = organizerIds.filter((cid) => cid !== mu.id); }}
							/>
						{/snippet}
					</PickerField>
					<FieldSaveState {saver} field="organizer_ids" />
				</div>
			{/if}

			<div class="space-y-1">
				<EventTypeField
					label={m.eventEdit_eventType()}
					noneLabel={m.eventEdit_eventTypeNone()}
					value={eventType}
					onpick={(type) => { eventType = type; }}
					invalid={!!saver.errorFor('event_type')}
					describedby="type-note"
				/>
				<FieldSaveState {saver} field="event_type" id="type-note" />
			</div>

			<div class="space-y-1">
				<Switch
					checked={isPublic}
					onCheckedChange={(e) => (isPublic = e.checked)}
					class="flex items-center justify-between gap-3"
				>
					<Switch.Label class="text-sm">{m.event_public()}</Switch.Label>
					<Switch.Control>
						<Switch.Thumb />
					</Switch.Control>
					<Switch.HiddenInput aria-describedby="public-hint public-note" />
				</Switch>
				<p id="public-hint" class="text-xs text-surface-600-400">{m.event_publicHint()}</p>
				<FieldSaveState {saver} field="is_public" id="public-note" />
			</div>

			<div class="space-y-1">
				<Switch
					checked={mealProvided}
					onCheckedChange={(e) => (mealProvided = e.checked)}
					class="flex items-center justify-between gap-3"
				>
					<Switch.Label class="text-sm">{m.event_mealProvided()}</Switch.Label>
					<Switch.Control>
						<Switch.Thumb />
					</Switch.Control>
					<Switch.HiddenInput aria-describedby="meal-hint meal-note" />
				</Switch>
				<p id="meal-hint" class="text-xs text-surface-600-400">{m.event_mealProvidedHint()}</p>
				<FieldSaveState {saver} field="meal_provided" id="meal-note" />
			</div>

			<div class="space-y-1">
				<div class="label">
					<label for="event-private-notes" class="field-label flex items-center gap-2">
						<Lock size={14} class="text-surface-400 shrink-0" />
						{m.eventEdit_privateNotes()}
					</label>
					<RichTextArea
						id="event-private-notes"
						bind:value={privateNotes}
						class="input"
						rows={8}
						placeholder={m.eventNew_privateNotesPlaceholder()}
						aria-invalid={!!saver.errorFor('private_notes')}
						aria-describedby="private-notes-hint private-notes-note"
						onblur={() => saver.save()}
					/>
				</div>
				<!-- Described rather than labelled: inside the label the hint would
				     be read out as part of the field's own name. -->
				<p id="private-notes-hint" class="text-xs text-surface-500">{m.eventNew_privateNotesHint()}</p>
				<FieldSaveState {saver} field="private_notes" id="private-notes-note" />
			</div>

			<div class="space-y-1">
				<div class="label">
					<label for="event-notes" class="field-label">{m.eventEdit_notes()}</label>
					<RichTextArea
						id="event-notes"
						bind:value={notes}
						class="input"
						rows={8}
						aria-invalid={!!saver.errorFor('notes')}
						aria-describedby="notes-note"
						onblur={() => saver.save()}
					/>
				</div>
				<FieldSaveState {saver} field="notes" id="notes-note" />
			</div>
		</div>

		<div class="space-y-3">
			<h3 class="font-semibold flex items-center gap-2"><Paperclip size={17} />{m.events_attachments()}</h3>
			{#if attachments.length > 0}
				<ul class="space-y-2" use:dragHandleZone={{ items: attachments, type: 'attachment', flipDurationMs: 150, dropTargetStyle: {}, zoneTabIndex: -1 }} use:verticalDragAxis onconsider={handleAttachmentConsider} onfinalize={handleAttachmentFinalize}>
					{#each attachments as att (att.id)}
						<li animate:flip={{ duration: 150 }} class="flex items-center gap-2 rounded-lg border border-surface-200-800 px-2 py-2">
							<DragHandle name={att.original_name} />
							<FileText size={18} class="shrink-0 text-surface-400" />
							<span class="min-w-0 flex-1 truncate text-sm">{att.original_name}</span>
							<button type="button" onclick={() => requestDeleteAttachment(att.id)} aria-label={m.common_delete()} class="shrink-0 rounded-md p-1.5 text-error-600-400 hover:bg-error-500/10 transition-colors"><X size={16} /></button>
						</li>
					{/each}
				</ul>
			{/if}
			{#if attachments.length < 10}
				<!-- This one uploads on drop rather than on submit, so the
				     progress belongs inside the frame rather than by the
				     save button. -->
				<FileDropzone
					accept="image/*,audio/*,application/pdf"
					maxFiles={10 - attachments.length}
					maxFileSize={maxAttachmentSize}
					imageMaxEdge={MAX_EDGE.attachment}
					disabled={uploadMutation.isPending}
					tracker={attachmentUpload}
					onFiles={uploadAttachmentFiles}
				/>
			{/if}
		</div>

		<!-- Last of the form, and the only block that leaves it: every row links
		     out to the setlist. Organizers get it too — attaching a setlist is
		     preparing the event, which is the job. Only the board reaches the
		     delete block below. -->
		<div class="space-y-3">
			<h3 class="font-semibold flex items-center gap-2"><ListMusic size={17} />{m.setlists_heading()}</h3>
			{#snippet setlistCardBody(sl: AttachedSetlist)}
				<a href="/fanfare/{data.fanfare.slug}/partitions/setlists/{sl.id}" class="flex min-w-0 flex-1 items-center gap-2">
					<span class="size-8 shrink-0 rounded-md bg-primary-500/10 text-primary-800-200 flex items-center justify-center"><ListMusic size={16} /></span>
					<span class="min-w-0">
						<span class="block font-medium text-sm line-clamp-1">{sl.name}</span>
						<span class="block text-xs text-surface-400">{m.setlists_tuneCount({ count: sl.tune_count })}</span>
					</span>
				</a>
				{#if sl.first_piece_id}
					<a href={playHref(sl.id, sl.first_piece_id)} aria-label={m.setlists_play()} class="shrink-0 rounded-md p-1.5 text-primary-800-200 hover:bg-primary-500/10 transition-colors"><Play size={16} /></a>
				{/if}
			{/snippet}
			<ul class="space-y-3" use:dragHandleZone={{ items: setlists, type: 'setlist', flipDurationMs: 150, dropTargetStyle: {}, zoneTabIndex: -1 }} use:verticalDragAxis onconsider={handleSetlistConsider} onfinalize={handleSetlistFinalize}>
				{#each setlists as sl (sl.id)}
					<li animate:flip={{ duration: 150 }} class="flex items-center gap-2 rounded-lg border border-surface-200-800 px-2 py-2">
						<DragHandle name={sl.name} />
						{@render setlistCardBody(sl)}
						<button type="button" onclick={() => detachSetlist(sl.id)} aria-label={m.setlists_remove()} class="shrink-0 rounded-md p-1.5 text-error-600-400 hover:bg-error-500/10 transition-colors"><X size={16} /></button>
					</li>
				{/each}
			</ul>
			<button type="button" onclick={chooseSetlists} class="btn preset-tonal w-full justify-center gap-2">
				<ListPlus />{m.setlists_add()}
			</button>
		</div>

		</fieldset>
	</form>
{/if}

<PickerSheet
	bind:open={choosingSetlists}
	title={m.setlists_eventSheet()}
	description={name}
	loading={bandSetlists.isPending}
	empty={m.setlists_noneToAdd()}
	groups={[{ items: offeredSetlists }]}
	value={chosenSetlistIds}
	multiple
	itemId={(sl) => sl.id}
	itemLabel={(sl) => sl.name}
	onpick={toggleSetlist}
	retry={bandSetlists.isError && !bandSetlists.data ? () => bandSetlists.refetch() : undefined}
>
	{#snippet item(sl)}
		<span class="flex items-center gap-3">
			<span class="size-8 shrink-0 rounded-md bg-primary-500/10 text-primary-800-200 flex items-center justify-center"><ListMusic size={16} /></span>
			<span class="min-w-0">
				<span class="flex items-center gap-1.5 text-sm font-medium"><span class="truncate {sl.is_active === false ? 'text-surface-500' : ''}">{sl.name}</span>{#if sl.is_active === false}<Archive size={13} class="shrink-0 text-surface-400" aria-hidden="true" /><span class="sr-only">{m.setlists_archivedBadge()}</span>{/if}</span>
				<span class="block truncate text-xs text-surface-500">{m.setlists_tuneCount({ count: sl.tune_count })} · {m.setlists_eventCount({ count: sl.event_count })}</span>
			</span>
		</span>
	{/snippet}
</PickerSheet>
<ConfirmDialog
	bind:open={showAttachmentDeleteDialog}
	description={m.events_removeAttachmentConfirm()}
	confirmLabel={m.common_delete()}
	onConfirm={confirmDeleteAttachment}
/>

<!-- Only the board deletes an event, and restores it until a job erases it
     with its answers and its files. -->
{#if data.musician.is_board}
	<ConfirmDialog
		bind:open={showDeleteDialog}
		description={m.eventDetail_deleteConfirmUntil({ date: lastRestoreDay() })}
		confirmLabel={m.events_delete()}
		onConfirm={handleDelete}
	/>
{/if}
