<script lang="ts">
import {
    FileText,
    Lock,
    Paperclip,
    Pencil,
    Plus,
    Trash2,
    X,
} from '@lucide/svelte';
import {
    createMutation,
    createQuery,
    useMutationState,
} from '@tanstack/svelte-query';
import { untrack } from 'svelte';
import { SvelteMap } from 'svelte/reactivity';
import { apiFetch } from '#lib/api.ts';
import { AutoSaver, refusal, type SaveBatch } from '#lib/autosave.svelte.ts';
import AutoSaveStatus from '#lib/components/AutoSaveStatus.svelte';
import Avatar from '#lib/components/Avatar.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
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
import { isOver, listDay, listTime } from '#lib/eventDates.ts';
import { eventLabel } from '#lib/eventTypes.ts';
import { formatEventDay } from '#lib/format.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import { uploadForm, writeDelete, writeJson } from '#lib/mutations/write.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    type EventGroupCandidate,
    eventGroupOptions,
    refreshEventGroups,
} from '#lib/queries/event-groups.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import {
    apiQuery,
    family,
    followUp,
    invalidateSection,
    qk,
    queryClient,
    serverData,
    serverDataFailed,
} from '#lib/query.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { offline } from '#lib/stores/network.ts';
import { toaster } from '#lib/toast.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let { data } = $props();

// The band of the group: in the list of all the bands, the scope is "all"
// and the band comes with the page.
const slug = $derived(data.fanfare.slug);
const scope = $derived(page.params.slug as string);
const groupId = $derived(page.params.groupId as string);
const inScope = $derived(scope === ALL_SCOPE ? `?f=${slug}` : '');
const groupHref = $derived(
    `/fanfare/${scope}/events/groups/${groupId}${inScope}`,
);
const apiPath = $derived(`/api/fanfare/${slug}/event-groups/${groupId}`);

const groupQuery = createQuery(() => ({
    ...eventGroupOptions(slug, groupId),
    // The form starts from what the server holds now.
    staleTime: 0,
}));
const group = $derived(groupQuery.data);
// What the server holds: never a copy saved on the device days ago.
const confirmed = $derived(
    serverData(groupQuery, eventGroupOptions(slug, groupId).queryKey),
);
const failed = $derived(
    serverDataFailed(groupQuery, eventGroupOptions(slug, groupId).queryKey),
);
const canManage = $derived(group?.can_manage ?? false);

// Nothing here would save for a reader who does not edit the group.
$effect(() => {
    if (group && !group.can_edit) {
        untrack(() => goto(groupHref, { replace: true }));
    }
});

let name = $state('');
let notes = $state('');
let privateNotes = $state('');
let organizerIds: string[] = $state([]);

/** The form's fields as the API names them, with the value each would send. */
function current(): Record<string, unknown> {
    return {
        name: name.trim(),
        notes: notes || null,
        private_notes: privateNotes || null,
        // Sending the field at all is what the API refuses off the board.
        ...(canManage ? { organizer_ids: [...organizerIds].sort() } : {}),
    };
}

/** What the server holds, as last sent; null until the group has loaded. */
let saved = $state.raw<Record<string, unknown> | null>(null);

// Fill the form once, from the first copy the server confirmed.
$effect(() => {
    const group = confirmed;
    if (!group || saved) return;
    untrack(() => {
        name = group.name;
        notes = group.notes ?? '';
        privateNotes = group.private_notes ?? '';
        organizerIds = group.organizers.map((o) => o.musician_id);
        saved = current();
        lastOrganizers = JSON.stringify([...organizerIds].sort());
    });
});

/** The fields that differ from the server, with their value. */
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

/** Build the save of what can be sent now: an empty name cannot. */
function prepare(include: (field: string) => boolean): SaveBatch | null {
    const fields = Object.keys(pending).filter(
        (field) => include(field) && (field !== 'name' || name.trim() !== ''),
    );
    if (fields.length === 0) return null;
    const values = current();
    const body: Record<string, unknown> = {};
    for (const field of fields) body[field] = values[field];
    return {
        fields,
        run: async () => {
            const response = await apiFetch(apiPath, {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            if (!response.ok) return refusal(response);
            const next = { ...saved };
            for (const field of fields) next[field] = values[field];
            saved = next;
            refreshEventGroups();
            // The lists name the group, and its organizers edit its events.
            invalidateSection('events', 'event');
            return null;
        },
    };
}

const saver = new AutoSaver({ prepare, pending: () => pending });

// The organizers save as soon as they change; the texts when left.
let lastOrganizers = '';
$effect(() => {
    const chosen = JSON.stringify([...organizerIds].sort());
    if (lastOrganizers === '' || chosen === lastOrganizers) return;
    lastOrganizers = chosen;
    untrack(() => saver.save());
});

// --- Organizers: the board names them among the line-up. ---
const musiciansQuery = createQuery(() => musiciansOptions(slug));
const lineUp = $derived(
    (musiciansQuery.data ?? []).filter((mu) => !mu.has_left && !mu.is_pending),
);
const organizerGroups = $derived([
    { label: m.fanfare_board(), items: lineUp.filter((mu) => mu.is_board) },
    {
        label: m.fanfare_navMembers(),
        items: lineUp.filter((mu) => !mu.is_board),
    },
]);

/** Name or drop an organizer. */
function toggleOrganizer(id: string) {
    organizerIds = organizerIds.includes(id)
        ? organizerIds.filter((other) => other !== id)
        : [...organizerIds, id];
}

// --- Its events: checked in the sheet, with the others to add. ---
let choosingEvents = $state(false);
const candidatesQuery = createQuery(() => ({
    // Apart from the group's key: adding an event refreshes the group, and
    // must not refetch this list under the open sheet.
    queryKey: qk.eventGroupCandidates(slug, groupId),
    queryFn: () => apiQuery<EventGroupCandidate[]>(`${apiPath}/candidates`),
    enabled: choosingEvents,
    staleTime: 0,
}));

/** An event the sheet offers: one of the group's, or one to add. */
interface Choice {
    id: string;
    label: string;
    detail: string;
    /** The other group it is in, which adding it takes it out of. */
    elsewhere: string | null;
    start: string;
    over: boolean;
}

/** The day and time of an event, for its row in the sheet. */
function when(event: {
    start_date: string;
    end_date: string | null;
    all_day: boolean;
}): string {
    const day = formatEventDay(event.start_date, event.all_day, {
        weekday: 'short',
        day: 'numeric',
        month: 'short',
        year: 'numeric',
    });
    return event.all_day ? day : `${day} · ${listTime(event)}`;
}

/** An event as the sheet lists it. */
function choice(
    event: {
        id: string;
        name: string | null;
        event_type: string | null;
        start_date: string;
        end_date: string | null;
        all_day: boolean;
        is_draft?: boolean;
    },
    elsewhere: string | null,
): Choice {
    return {
        id: event.id,
        label: eventLabel(event),
        detail: event.is_draft
            ? `${when(event)} · ${m.events_draft()}`
            : when(event),
        elsewhere,
        start: event.start_date,
        over: isOver(event),
    };
}

const groupEventIds = $derived(group?.events.map((event) => event.id) ?? []);

// Every event the sheet has offered since it opened, so a row stays put while
// the event moves in or out of the group: a row that vanished under the
// finger would close the sheet.
const offered = new SvelteMap<string, Choice>();
$effect(() => {
    if (!choosingEvents) {
        untrack(() => offered.clear());
        return;
    }
    const choices = [
        ...(group?.events ?? []).map((event) => choice(event, null)),
        ...(candidatesQuery.data ?? []).map((event) =>
            choice(event, event.group?.name ?? null),
        ),
    ];
    untrack(() => {
        for (const item of choices) {
            if (!offered.has(item.id)) offered.set(item.id, item);
        }
    });
});

// The group's events, checked, among the others: those to come the closest
// first, then those over the latest first.
const choiceGroups = $derived.by(() => {
    const all = [...offered.values()];
    return [
        {
            label: m.eventGroups_upcoming(),
            items: all
                .filter((item) => !item.over)
                .sort((a, b) => a.start.localeCompare(b.start)),
        },
        {
            label: m.eventGroups_past(),
            items: all
                .filter((item) => item.over)
                .sort((a, b) => b.start.localeCompare(a.start)),
        },
    ];
});

/** Read the group and the lists again after its events changed. Resolves
 *  once the group is read again, which ticks the event in the sheet. */
function eventsChanged(): Promise<void> {
    void queryClient.invalidateQueries({ queryKey: family('eventGroups') });
    invalidateSection('events', 'event');
    return queryClient.invalidateQueries({ queryKey: family('eventGroup') });
}

/** The key of the writes that add an event to the group or take it out. */
const EVENT_CHANGE = ['group-events'];

// A write stays pending until the group is read again (its onSuccess returns
// the read), so a row's spinner hands over to its new tick with no gap.
const addMutation = createMutation(() => ({
    mutationKey: EVENT_CHANGE,
    mutationFn: (eventId: string) =>
        writeJson('POST', `${apiPath}/events`, { event_ids: [eventId] }),
    onSuccess: () => eventsChanged(),
    onError: (err: Error) => {
        toaster.error({
            description: writeErrorMessage(err, m.eventGroups_addFailed),
        });
    },
}));

const removeMutation = createMutation(() => ({
    mutationKey: EVENT_CHANGE,
    mutationFn: (eventId: string) =>
        writeDelete(`${apiPath}/events/${eventId}`),
    onSuccess: async (_result, eventId) => {
        // The last event out takes the group with it.
        if (groupEventIds.length === 1 && groupEventIds[0] === eventId) {
            saver.release();
            void eventsChanged();
            await followUp(goto(`/fanfare/${scope}/events`, { replace: true }));
            return;
        }
        await eventsChanged();
    },
    onError: (err: Error) => {
        toaster.error({
            description: writeErrorMessage(err, m.eventGroups_removeFailed),
        });
    },
}));

/** The events on their way into the group or out of it. */
const changingEvents = useMutationState({
    filters: { mutationKey: EVENT_CHANGE, status: 'pending' },
    select: (mutation) => mutation.state.variables as string,
});

/** Add an event to the group, or take it out. */
function toggleEvent(eventId: string) {
    if (writesBlocked() || changingEvents.includes(eventId)) return;
    if (groupEventIds.includes(eventId)) removeMutation.mutate(eventId);
    else addMutation.mutate(eventId);
}

// --- Its files, sent as soon as they are dropped. ---
const upload = new UploadTracker();
const maxAttachmentSize = $derived(
    (data.fanfare as { max_attachment_size?: number }).max_attachment_size ??
        10_485_760,
);
const attachments = $derived(group?.attachments ?? []);
let fileToDelete = $state<string | null>(null);
let confirmingFileDelete = $state(false);

const uploadMutation = createMutation(() => ({
    mutationFn: (form: FormData) =>
        uploadForm(`${apiPath}/attachments`, form, upload),
    onSuccess: () => refreshEventGroups(),
    onError: (err: Error) => {
        toaster.error({
            description: writeErrorMessage(err, m.events_uploadError),
        });
    },
}));

const deleteFileMutation = createMutation(() => ({
    mutationFn: (attachmentId: string) =>
        writeDelete(`${apiPath}/attachments/${attachmentId}`),
    onSuccess: () => refreshEventGroups(),
}));

/** Send the files picked or dropped. */
function uploadFiles(files: File[]) {
    if (writesBlocked() || files.length === 0) return;
    const form = new FormData();
    for (const file of files) form.append('files', file);
    uploadMutation.mutate(form);
}

/** Delete the file the dialog asked about. Resolves to why it failed, for the
 *  dialog. */
async function confirmFileDelete(): Promise<string | undefined> {
    if (writesBlocked() || !fileToDelete) return;
    try {
        await deleteFileMutation.mutateAsync(fileToDelete);
    } catch (err) {
        return writeErrorMessage(err, m.events_failedToDeleteAttachment);
    }
    fileToDelete = null;
}

// --- Deleting the group: its events stay. ---
let confirmingDelete = $state(false);

const deleteMutation = createMutation(() => ({
    mutationFn: () => writeDelete(apiPath),
    onSuccess: async () => {
        eventsChanged();
        await followUp(goto(`/fanfare/${scope}/events`, { replace: true }));
    },
    onError: () => saver.reclaim(),
}));

/** Delete the group and go back to the agenda. Resolves to why it failed, for
 *  the dialog. */
async function deleteGroup(): Promise<string | undefined> {
    if (writesBlocked() || deleteMutation.isPending) return;
    saver.release();
    try {
        await deleteMutation.mutateAsync();
    } catch (err) {
        return writeErrorMessage(err, m.eventGroups_deleteFailed);
    }
}

// Whoever edits the group may delete it: its organizers as the board.
const headerActions = $derived<HeaderAction[]>(
    group?.can_edit
        ? [
              {
                  icon: Trash2,
                  label: m.eventGroups_delete(),
                  onclick: () => {
                      confirmingDelete = true;
                  },
              },
          ]
        : [],
);
</script>

<svelte:head>
	<title>{m.eventGroups_editHeading()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.eventGroups_editHeading()} subtitle={group?.name ?? null} actions={headerActions} backHref={groupHref} />

{#if failed && !saved}
	<LoadFailure retry={() => groupQuery.refetch()} />
{:else if groupQuery.isPending || !saved}
	<SkeletonList count={1} lines={6} />
{:else}
	<!-- No Save button: each change is saved on its own (see AutoSaver).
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

			<div class="space-y-1">
				<label class="label">
					<span class="field-label">{m.eventGroups_name()}</span>
					<input
						type="text"
						bind:value={name}
						class="input"
						maxlength="200"
						required
						aria-invalid={!!saver.errorFor('name')}
						aria-describedby="group-name-note"
						onblur={() => saver.save()}
					/>
				</label>
				<FieldSaveState {saver} field="name" id="group-name-note" />
			</div>

			{#if canManage}
				<div class="space-y-1">
					<PickerField
						label={m.eventGroups_organizers({ count: 2 })}
						title={m.eventGroups_organizersPick()}
						groups={organizerGroups}
						value={organizerIds}
						multiple
						itemId={(mu) => mu.id}
						itemLabel={(mu) => mu.user_name}
						onpick={toggleOrganizer}
						describedby="group-organizers-hint"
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
								onremove={() => toggleOrganizer(mu.id)}
							/>
						{/snippet}
					</PickerField>
					<p id="group-organizers-hint" class="text-xs text-surface-500">{m.eventGroups_organizersHelp()}</p>
					<FieldSaveState {saver} field="organizer_ids" />
				</div>
			{/if}

			<section class="space-y-2" aria-labelledby="group-events-heading">
				<h3 id="group-events-heading" class="font-semibold">{m.eventGroups_events()}</h3>
				<ul class="space-y-1" role="list">
					{#each group?.events ?? [] as event (event.id)}
						{@const day = listDay(event)}
						<li class="flex items-center gap-2 rounded-lg border border-surface-200-800 py-1 pr-1" data-group-event={event.id}>
							<time datetime={event.start_date} class="flex w-12 shrink-0 flex-col items-center leading-tight">
								<span class="text-xs font-semibold text-surface-600-400">{day.weekday}</span>
								<span class="text-lg font-semibold">{day.day}</span>
							</time>
							<span class="min-w-0 flex-1">
								<span class="block truncate text-sm font-medium">{eventLabel(event)}</span>
								<span class="block truncate text-xs text-surface-600-400">{listTime(event)}</span>
							</span>
							<!-- Whoever edits the group edits each of its events. -->
							<a
								href="/fanfare/{slug}/events/{event.id}/edit"
								class="relative grid size-12 shrink-0 place-items-center rounded-full text-surface-600-400 button-press"
								aria-label={m.eventGroups_editEvent({ name: eventLabel(event) })}
								title={m.eventGroups_editEvent({ name: eventLabel(event) })}
							><Pencil size={18} aria-hidden="true" /></a>
							<button
								type="button"
								class="relative grid size-12 shrink-0 place-items-center rounded-full text-surface-600-400 button-press"
								aria-label={m.eventGroups_takeOut({ name: eventLabel(event) })}
								disabled={removeMutation.isPending}
								onclick={() => toggleEvent(event.id)}
							><X size={18} /></button>
						</li>
					{/each}
				</ul>
				<button type="button" class="btn w-full preset-tonal-primary" onclick={() => (choosingEvents = true)}>
					<Plus size={18} aria-hidden="true" />{m.eventGroups_addEvents()}
				</button>
				{#if canManage}
					<a href="/fanfare/{slug}/events/new?group={groupId}" class="btn w-full preset-tonal-primary">
						<Plus size={18} aria-hidden="true" />{m.eventGroups_newEvent()}
					</a>
				{/if}
			</section>

			<div class="space-y-1">
				<div class="label">
					<label for="group-notes" class="field-label">{m.eventGroups_notes()}</label>
					<RichTextArea
						id="group-notes"
						bind:value={notes}
						class="input"
						rows={6}
						aria-invalid={!!saver.errorFor('notes')}
						aria-describedby="group-notes-note"
						onblur={() => saver.save()}
					/>
				</div>
				<FieldSaveState {saver} field="notes" id="group-notes-note" />
			</div>

			<div class="space-y-1">
				<div class="label">
					<label for="group-private-notes" class="field-label flex items-center gap-2">
						<Lock size={14} class="text-surface-400 shrink-0" />
						{m.eventGroups_privateNotes()}
					</label>
					<RichTextArea
						id="group-private-notes"
						bind:value={privateNotes}
						class="input"
						rows={6}
						aria-invalid={!!saver.errorFor('private_notes')}
						aria-describedby="group-private-notes-hint group-private-notes-note"
						onblur={() => saver.save()}
					/>
				</div>
				<p id="group-private-notes-hint" class="text-xs text-surface-500">{m.eventGroups_privateNotesHint()}</p>
				<FieldSaveState {saver} field="private_notes" id="group-private-notes-note" />
			</div>

			<div class="space-y-3">
				<h3 class="font-semibold flex items-center gap-2"><Paperclip size={17} />{m.eventGroups_files()}</h3>
				{#if attachments.length > 0}
					<ul class="space-y-2">
						{#each attachments as att (att.id)}
							<li class="flex items-center gap-2 rounded-lg border border-surface-200-800 px-2 py-2">
								<FileText size={18} class="shrink-0 text-surface-400" />
								<span class="min-w-0 flex-1 truncate text-sm">{att.original_name}</span>
								<button
									type="button"
									onclick={() => {
										fileToDelete = att.id;
										confirmingFileDelete = true;
									}}
									aria-label={m.common_delete()}
									class="shrink-0 rounded-md p-1.5 text-error-600-400 hover:bg-error-500/10 transition-colors"
								><X size={16} /></button>
							</li>
						{/each}
					</ul>
				{/if}
				{#if attachments.length < 10}
					<FileDropzone
						accept="image/*,audio/*,application/pdf"
						maxFiles={10 - attachments.length}
						maxFileSize={maxAttachmentSize}
						imageMaxEdge={MAX_EDGE.attachment}
						disabled={uploadMutation.isPending}
						tracker={upload}
						onFiles={uploadFiles}
					/>
				{/if}
			</div>
		</fieldset>
	</form>

	<PickerSheet
		bind:open={choosingEvents}
		title={m.eventGroups_addEvents()}
		description={group?.name}
		loading={candidatesQuery.isPending}
		empty={m.eventGroups_noneToAdd()}
		groups={choiceGroups}
		value={groupEventIds}
		multiple
		pendingIds={changingEvents}
		itemId={(choice) => choice.id}
		itemLabel={(choice) => choice.label}
		onpick={toggleEvent}
		retry={candidatesQuery.isError && !candidatesQuery.data ? () => candidatesQuery.refetch() : undefined}
	>
		{#snippet item(choice)}
			<span class="min-w-0">
				<span class="block truncate text-sm font-medium">{choice.label}</span>
				<span class="block truncate text-xs text-surface-500">{choice.detail}</span>
				{#if choice.elsewhere}
					<span class="block truncate text-xs font-semibold text-warning-700-300">{m.eventGroups_inGroup({ name: choice.elsewhere })}</span>
				{/if}
			</span>
		{/snippet}
	</PickerSheet>

	<ConfirmDialog
		bind:open={confirmingFileDelete}
		description={m.events_removeAttachmentConfirm()}
		confirmLabel={m.common_delete()}
		onConfirm={confirmFileDelete}
	/>
	<ConfirmDialog
		bind:open={confirmingDelete}
		title={m.eventGroups_deleteTitle({ name: group?.name ?? '' })}
		description={m.eventGroups_deleteDescription()}
		confirmLabel={m.eventGroups_delete()}
		onConfirm={deleteGroup}
	/>
{/if}
