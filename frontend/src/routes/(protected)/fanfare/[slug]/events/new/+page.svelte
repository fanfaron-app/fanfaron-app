<script lang="ts">
import { Lock, Paperclip, X } from '@lucide/svelte';
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import Avatar from '#lib/components/Avatar.svelte';
import EventGroupField from '#lib/components/EventGroupField.svelte';
import EventTypeField from '#lib/components/EventTypeField.svelte';
import FileDropzone from '#lib/components/FileDropzone.svelte';
import OrganizerChip from '#lib/components/OrganizerChip.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PickerField from '#lib/components/PickerField.svelte';
import RichTextArea from '#lib/components/RichTextArea.svelte';
import UploadProgress from '#lib/components/UploadProgress.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import {
    type DateInputs,
    datesPayload,
    endAfterStart,
    toDayInputs,
    toTimeInputs,
} from '#lib/eventDates.ts';
import { publicByDefault } from '#lib/eventTypes.ts';
import { formatBytes } from '#lib/format.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import { uploadForm, writeJson } from '#lib/mutations/write.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { family, followUp } from '#lib/query.ts';
import { toaster } from '#lib/toast.ts';
import { totalSize } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let { data } = $props();

// Only the board sees a draft, until it publishes it.
let isDraft = $state(false);
let name = $state('');
let startDate = $state('');
let endDate = $state('');
let allDay = $state(false);
// The times typed before the switch was turned on, put back when it is off.
let timesBeforeAllDay: DateInputs | null = null;

/** Turn the event into an all-day one or back, keeping its days. */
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

/** Fill the end of a timed event with its start, or move it along. A start
 *  cleared on the way, as while a date is typed, keeps the last one to move
 *  from. */
function moveEndWithStart() {
    if (!endTypedFirst) {
        endDate = endAfterStart(startBefore, startDate, endDate);
    }
    if (startDate) startBefore = startDate;
}
let location = $state('');
// The festival, weekend or tour the event joins, or the name of the group
// made with it.
// "New event in this group" on a group's edit page chooses it already.
/** The group this form was opened from, whose page the back arrow returns
 *  to. Picking another group in the form does not change it. */
const fromGroup = page.url.searchParams.get('group');
let groupId: string | null = $state(fromGroup);
let newGroupName: string | null = $state(null);
let notes = $state('');
let privateNotes = $state('');
let eventType = $state('');
// Whether the event goes on the band's public calendar. It follows the type
// until the person sets it: busking, festivals and contracts start public.
let isPublic = $state(false);
// Most events have none: the musicians' diets only count where there is one.
let mealProvided = $state(false);
let publicTouched = false;

/** Pick the type, and the public default with it unless already chosen. */
function pickType(type: string) {
    eventType = type;
    if (!publicTouched) isPublic = publicByDefault(type);
}
// svelte-ignore state_referenced_locally
let organizerIds: string[] = $state([data.musician.id]);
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
let error = $state('');

let files: File[] = $state([]);

const maxFileSize = $derived(
    (data.fanfare as { max_attachment_size?: number }).max_attachment_size ??
        10_485_760,
);

const upload = new UploadTracker();

function removeFile(index: number) {
    files = files.filter((_, i) => i !== index);
}

/** Send the files picked for the new event. A failure does not undo the
 *  event: it exists, and its files can be added from its edit page. */
async function uploadFiles(eventId: string) {
    const form = new FormData();
    for (const file of files) form.append('files', file);
    try {
        await uploadForm(
            `/api/fanfare/${page.params.slug}/events/${eventId}/attachments`,
            form,
            upload,
        );
    } catch (err) {
        toaster.error({
            description: writeErrorMessage(err, m.events_uploadError),
        });
    }
}

// The new event, then its files: the event page opens once both are sent.
const createEvent = createMutation(() => ({
    mutationFn: (body: Record<string, unknown>) =>
        writeJson<{ id: string }>(
            'POST',
            `/api/fanfare/${page.params.slug}/events`,
            body,
        ),
    meta: {
        invalidates: [
            family('events'),
            family('event'),
            family('eventGroups'),
            family('eventGroup'),
        ],
    },
    onSuccess: async (created) => {
        if (files.length > 0) await uploadFiles(created.id);
        await followUp(
            goto(`/fanfare/${page.params.slug}/events/${created.id}`),
        );
    },
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.eventNew_failedToCreate);
    },
}));

/** Create the event from the form. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (writesBlocked()) return;
    error = '';
    const dates = datesPayload({ start: startDate, end: endDate }, allDay);
    const body: Record<string, unknown> = {
        name: name.trim() || null,
        start_date: dates.start_date,
        all_day: allDay,
        organizer_ids: organizerIds,
    };
    if (dates.end_date) body.end_date = dates.end_date;
    if (location) body.location = location;
    if (notes) body.notes = notes;
    if (privateNotes) body.private_notes = privateNotes;
    if (eventType) body.event_type = eventType;
    if (isDraft) body.is_draft = true;
    body.is_public = isPublic;
    body.meal_provided = mealProvided;
    if (newGroupName) body.new_group_name = newGroupName;
    else if (groupId) body.group_id = groupId;
    createEvent.mutate(body);
}
</script>

<svelte:head>
	<title>{m.eventNew_heading()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader
	title={m.eventNew_heading()}
	backHref={fromGroup
		? `/fanfare/${data.fanfare.slug}/events/groups/${fromGroup}`
		: `/fanfare/${data.fanfare.slug}/events`}
/>

<section class="space-y-4">
	<form onsubmit={handleSubmit} class="space-y-4">
		<div class="space-y-1">
			<Switch
				checked={isDraft}
				onCheckedChange={(e) => { isDraft = e.checked; }}
				class="flex items-center justify-between gap-3"
			>
				<Switch.Label class="text-sm">{m.events_draft()}</Switch.Label>
				<Switch.Control>
					<Switch.Thumb />
				</Switch.Control>
				<Switch.HiddenInput aria-describedby="draft-hint" />
			</Switch>
			<p id="draft-hint" class="text-xs text-surface-600-400">{m.eventNew_draftHint()}</p>
		</div>

		<label class="label">
			<span class="field-label">{m.eventNew_name()}</span>
			<input
				type="text"
				bind:value={name}
				maxlength="200"
				class="input"
				placeholder={m.eventNew_namePlaceholder()}
			/>
		</label>

		<EventGroupField
			slug={page.params.slug as string}
			value={groupId}
			pendingName={newGroupName}
			suggestedName={name}
			onpick={(id) => { groupId = id; newGroupName = null; }}
			oncreate={(groupName) => { newGroupName = groupName; groupId = null; }}
		/>

		<!-- Start and end read as one interval, so they pair up whenever there is
		     room for two. `auto-fit` and not a breakpoint: the width that decides
		     is the detail pane's, not the window's, and the two do not grow
		     together — the pane is *narrower* at 840px (nav rail + master take
		     400px) than at 839px, where it spans the screen. The 15.5rem floor is
		     the control's intrinsic width (216px measured in Chrome, fr-FR) plus
		     room for locales that append AM/PM; below it Chrome silently clips the
		     minutes under the calendar icon. -->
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
		<div class="grid gap-4 grid-cols-[repeat(auto-fit,minmax(15.5rem,1fr))]">
			{#if allDay}
				<label class="label min-w-0">
					<span class="field-label">{m.events_firstDay()}</span>
					<input
						type="date"
						bind:value={startDate}
						onchange={dropPassedLastDay}
						required
						class="input min-w-0"
					/>
				</label>

				<div class="min-w-0 space-y-1">
					<label class="label min-w-0">
						<span class="field-label">{m.events_lastDay()}</span>
						<input
							type="date"
							bind:value={endDate}
							min={startDate}
							onchange={dropPassedLastDay}
							class="input min-w-0"
							aria-describedby="last-day-hint"
						/>
					</label>
					<p id="last-day-hint" class="text-xs text-surface-600-400">{m.events_lastDayHint()}</p>
				</div>
			{:else}
				<label class="label min-w-0">
					<span class="field-label">{m.eventNew_startDate()}</span>
					<input
						type="datetime-local"
						bind:value={startDate}
						required
						onfocus={keepStart}
						onchange={moveEndWithStart}
						onblur={leaveStart}
						class="input min-w-0"
					/>
				</label>

				<div class="min-w-0 space-y-1">
					<label class="label min-w-0">
						<span class="field-label">{m.eventNew_endDate()}</span>
						<input
							type="datetime-local"
							bind:value={endDate}
							min={startDate}
							oninput={keepTypedEnd}
							class="input min-w-0"
							aria-describedby="end-hint"
						/>
					</label>
					<p id="end-hint" class="text-xs text-surface-600-400">{m.events_endHint()}</p>
				</div>
			{/if}
		</div>

		<label class="label">
			<span class="field-label">{m.eventNew_location()}</span>
			<input
				type="text"
				bind:value={location}
				class="input"
				placeholder={m.eventNew_locationPlaceholder()}
			/>
		</label>

		{#if allMusicians.length > 0}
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
			</div>
		{/if}

		<EventTypeField
			label={m.eventNew_eventType()}
			noneLabel={m.eventNew_eventTypeNone()}
			value={eventType}
			onpick={pickType}
		/>

		<div class="space-y-1">
			<Switch
				checked={isPublic}
				onCheckedChange={(e) => {
					isPublic = e.checked;
					publicTouched = true;
				}}
				class="flex items-center justify-between gap-3"
			>
				<Switch.Label class="text-sm">{m.event_public()}</Switch.Label>
				<Switch.Control>
					<Switch.Thumb />
				</Switch.Control>
				<Switch.HiddenInput aria-describedby="public-hint" />
			</Switch>
			<p id="public-hint" class="text-xs text-surface-600-400">{m.event_publicHint()}</p>
		</div>

		<div class="space-y-1">
			<Switch
				checked={mealProvided}
				onCheckedChange={(e) => { mealProvided = e.checked; }}
				class="flex items-center justify-between gap-3"
			>
				<Switch.Label class="text-sm">{m.event_mealProvided()}</Switch.Label>
				<Switch.Control>
					<Switch.Thumb />
				</Switch.Control>
				<Switch.HiddenInput aria-describedby="meal-hint" />
			</Switch>
			<p id="meal-hint" class="text-xs text-surface-600-400">{m.event_mealProvidedHint()}</p>
		</div>

		<div class="space-y-1">
			<div class="label">
				<label for="event-private-notes" class="field-label flex items-center gap-2">
					<Lock size={14} class="text-surface-400 shrink-0" />
					{m.eventNew_privateNotes()}
				</label>
				<RichTextArea
					id="event-private-notes"
					bind:value={privateNotes}
					class="input"
					rows={8}
					placeholder={m.eventNew_privateNotesPlaceholder()}
					aria-describedby="private-notes-hint"
				/>
			</div>
			<!-- Described rather than labelled: inside the label the hint would be
			     read out as part of the field's own name. -->
			<p id="private-notes-hint" class="text-xs text-surface-500">{m.eventNew_privateNotesHint()}</p>
		</div>

		<div class="label">
			<label for="event-notes" class="field-label">{m.eventNew_notes()}</label>
			<RichTextArea
				id="event-notes"
				bind:value={notes}
				class="input"
				rows={8}
				placeholder={m.eventNew_notesPlaceholder()}
			/>
		</div>

		<div class="space-y-2">
			<span class="field-label">{m.events_attachments()}</span>

			{#if files.length > 0}
				<div class="space-y-1">
					{#each files as file, i}
						<div class="flex items-center gap-2 text-sm card preset-outlined-surface-200-800 px-3 py-2">
							<Paperclip size={14} class="text-surface-400 shrink-0" />
							<span class="truncate flex-1">{file.name}</span>
							<span class="text-xs text-surface-400 shrink-0">{formatBytes(file.size)}</span>
							<button
								type="button"
								class="p-1 hover:text-error-600-400 transition-colors"
								onclick={() => removeFile(i)}
								aria-label={m.common_delete()}
							>
								<X size={14} />
							</button>
						</div>
					{/each}
				</div>
			{/if}

			{#if files.length < 10}
				<FileDropzone
					accept="image/*,audio/*,application/pdf"
					maxFiles={10 - files.length}
					{maxFileSize}
					imageMaxEdge={MAX_EDGE.attachment}
					currentSize={totalSize(files)}
					onFiles={(fs) => (files = [...files, ...fs])}
				/>
			{/if}
		</div>

		{#if error}
			<p class="text-error-600-400 text-sm" role="alert">{error}</p>
		{/if}

		<UploadProgress tracker={upload} />

		<div class="flex gap-3 border-t border-surface-200-800 pt-5">
			<button
				use:writeGuard
				type="submit"
				class="btn preset-filled-primary-500 flex-1"
				disabled={createEvent.isPending}
			>
				{createEvent.isPending ? m.eventNew_creating() : isDraft ? m.eventNew_saveDraft() : m.eventNew_createEvent()}
			</button>
		</div>
	</form>
</section>
