<script lang="ts">
import {
    ChevronRight,
    File as FileIcon,
    FileText,
    Trash2,
    X,
} from '@lucide/svelte';
import { Dialog, Switch } from '@skeletonlabs/skeleton-svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import { untrack } from 'svelte';
import { SvelteSet } from 'svelte/reactivity';
import { apiFetch, apiUrl } from '#lib/api.ts';
import type { Attachment, Part } from '#lib/attachments.ts';
import { AutoSaver, refusal, type SaveBatch } from '#lib/autosave.svelte.ts';
import ArrangerField from '#lib/components/ArrangerField.svelte';
import AutoSaveStatus from '#lib/components/AutoSaveStatus.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import FieldSaveState from '#lib/components/FieldSaveState.svelte';
import FileDropzone from '#lib/components/FileDropzone.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PartInstrumentPicker from '#lib/components/PartInstrumentPicker.svelte';
import RichTextArea from '#lib/components/RichTextArea.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import UploadProgress from '#lib/components/UploadProgress.svelte';
import { formatDuration, parseDuration } from '#lib/duration.ts';
import { writeErrorMessage } from '#lib/errors.ts';
import { refreshFanfareContext } from '#lib/fanfare-context.ts';
import { formatBytes } from '#lib/format.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { writeDelete } from '#lib/mutations/write.ts';
import { writesBlocked } from '#lib/offline/guard.ts';
import { offlineImage } from '#lib/offline/image.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    type Arranger,
    guessInstruments,
    type InstrumentOption,
    serializeArrangers,
} from '#lib/pieces.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { followUp, invalidateSection, queryClient } from '#lib/query.ts';
import { foldText } from '#lib/search.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { offline } from '#lib/stores/network.ts';
import { bumpPieces } from '#lib/stores/piecesVersion.ts';
import { toaster } from '#lib/toast.ts';
import { apiUpload, totalSize } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const { data } = $props();

interface ExistingPart {
    id: string;
    original_name: string;
    /** Its first page, once the server has drawn it. */
    thumbnail_url: string | null;
    label: string;
    instrumentIds: string[];
    /** Catalog kinds the band has no instrument for yet, such as the
     *  conductor. The save turns them into instruments, off the line-up. */
    instrumentKinds: string[];
}

interface PendingPart {
    /** A local key for the part, used until the server gives it an id. */
    key: string;
    file: File;
    instrumentIds: string[];
    instrumentKinds: string[];
    label: string;
}

interface ExistingAttachment {
    id: string;
    original_name: string;
    content_type: string;
}

const instruments = $derived(data.instruments as InstrumentOption[]);
const otherInstruments = $derived(
    (data.other_instruments ?? []) as InstrumentOption[],
);
const pieceId = $derived(data.piece.id);

let title = $state(data.piece.title);
let composer = $state(data.piece.composer ?? '');
let notes = $state(data.piece.notes ?? '');
let durationText = $state(durationField(data.piece.duration_seconds));
/** True once the duration field loses focus or the form is sent, false again
 *  on the next keystroke. The error for an invalid duration shows only then. */
let durationLeft = $state(false);
const durationTyped = $derived(parseDuration(durationText));

/** Show the error if the duration is invalid, and save it if it is valid. */
function leaveDuration() {
    durationLeft = true;
    saver.save();
}
let isActive = $state<boolean>(data.piece.is_active);
let existingParts: ExistingPart[] = $state(
    (data.piece.parts as Part[]).map((p) => ({
        id: p.id,
        original_name: p.original_name,
        thumbnail_url: p.thumbnail_url,
        label: p.label ?? '',
        instrumentIds: [...p.instrument_ids],
        instrumentKinds: [],
    })),
);
let removedIds: string[] = $state([]);
let newParts: PendingPart[] = $state([]);
let existingAttachments: ExistingAttachment[] = $state(
    ((data.piece.attachments ?? []) as Attachment[]).map((a) => ({
        id: a.id,
        original_name: a.original_name,
        content_type: a.content_type,
    })),
);
let removedAttachmentIds: string[] = $state([]);
let newAttachments: File[] = $state([]);

const upload = new UploadTracker();

// New parts and new attachments share one request, so they share the ceiling.
const selectedSize = $derived(
    totalSize(newParts.map((p) => p.file)) + totalSize(newAttachments),
);

let removeTargetId: string | null = $state(null);
let showRemoveDialog = $state(false);

let removeAttachmentTargetId: string | null = $state(null);
let showRemoveAttachmentDialog = $state(false);

// Same key as the members master. Only the board reaches this page, so no
// enabled guard: everyone who gets here needs the list.
const musiciansQuery = createQuery(() =>
    musiciansOptions(page.params.slug as string),
);
const musicians = $derived(
    (musiciansQuery.data ?? [])
        .filter(
            (mus) => mus.role !== 'GUEST' && !mus.has_left && !mus.is_pending,
        )
        .map((mus) => ({
            id: mus.id,
            name: mus.user_name,
            avatar: mus.avatar,
        })),
);
let arrangers = $state<Arranger[]>(data.piece.arrangers);

function removeExisting(id: string) {
    removedIds = [...removedIds, id];
    existingParts = existingParts.filter((p) => p.id !== id);
}

function askRemoveExisting(id: string) {
    removeTargetId = id;
    showRemoveDialog = true;
}

function confirmRemoveExisting() {
    if (removeTargetId) removeExisting(removeTargetId);
    removeTargetId = null;
}

function removeExistingAttachment(id: string) {
    removedAttachmentIds = [...removedAttachmentIds, id];
    existingAttachments = existingAttachments.filter((a) => a.id !== id);
}

function askRemoveAttachment(id: string) {
    removeAttachmentTargetId = id;
    showRemoveAttachmentDialog = true;
}

function confirmRemoveAttachment() {
    if (removeAttachmentTargetId)
        removeExistingAttachment(removeAttachmentTargetId);
    removeAttachmentTargetId = null;
}

function addAttachments(newFiles: File[]) {
    for (const file of newFiles) newAttachments.push(file);
}

function removeNewAttachment(index: number) {
    newAttachments = newAttachments.filter((_, i) => i !== index);
}

function addFiles(newFiles: File[]) {
    for (const file of newFiles) {
        newParts.push({
            key: crypto.randomUUID(),
            file,
            ...guessedInstruments(file.name),
            label: '',
        });
    }
}

/** A part's picks, with each kind the band now has an instrument for turned
 *  into that instrument's id. */
function resolvedKinds(ids: string[], kinds: string[]) {
    const found = otherInstruments.filter((o) => kinds.includes(o.kind));
    return {
        instrumentIds: [
            ...ids,
            ...found.map((o) => o.id).filter((id) => !ids.includes(id)),
        ],
        instrumentKinds: kinds.filter((k) => !found.some((o) => o.kind === k)),
    };
}

/** The instruments guessed from a file name: the band's own by id, the
 *  others by id when the band keeps them already, by kind otherwise. */
function guessedInstruments(name: string) {
    const { ids, kinds } = guessInstruments(name, instruments);
    const known = otherInstruments.filter((o) =>
        kinds.includes(o.kind as never),
    );
    return {
        instrumentIds: [...ids, ...known.map((o) => o.id)],
        instrumentKinds: kinds.filter((k) => !known.some((o) => o.kind === k)),
    };
}

function removeNew(index: number) {
    newParts = newParts.filter((_, i) => i !== index);
}

// --- One part at a time, in a sheet ---
// The list shows each part on one line; its desks and label are changed in a
// sheet, so the page does not repeat every desk of the band under every part.

/** The part whose sheet is open: an uploaded one by id, a pending one by key. */
let editing = $state<{ id: string } | { key: string } | null>(null);
const editingExisting = $derived.by(() => {
    const target = editing;
    if (!target || !('id' in target)) return null;
    return existingParts.find((p) => p.id === target.id) ?? null;
});
const editingNew = $derived.by(() => {
    const target = editing;
    if (!target || !('key' in target)) return null;
    return newParts.find((p) => p.key === target.key) ?? null;
});
const editingPart = $derived(editingExisting ?? editingNew);

// A part removed while its sheet is open takes the sheet with it. One that
// finishes uploading is followed instead, under its new id (adoptCreated).
$effect(() => {
    if (editing && !editingPart) editing = null;
});

/** The desks a part is written for, by name; empty when none is one of the
 *  band's, which the row then asks to fix. Not its label: labels in the wild
 *  repeat the instrument, as the piece page found. */
function partTitle(p: {
    instrumentIds: string[];
    instrumentKinds: string[];
}): string {
    return [
        ...[...instruments, ...otherInstruments]
            .filter((inst) => p.instrumentIds.includes(inst.id))
            .map((inst) => inst.kind),
        ...p.instrumentKinds,
    ]
        .map((kind) => instrumentKindLabel(kind))
        .join(', ');
}

/** A row's second line: the label when it says more than the desk above it,
 *  then the file. Two parts for one desk differ by it. */
function partDetail(desks: string, label: string, file: string): string {
    const said = label.trim();
    const extra = said && foldText(said) !== foldText(desks) ? said : '';
    return [extra, file].filter(Boolean).join(' · ');
}

/** Remove the part whose sheet is open. An uploaded one asks first. */
function removeEditing() {
    const existing = editingExisting;
    const pending = editingNew;
    editing = null;
    if (existing) askRemoveExisting(existing.id);
    else if (pending) removeNew(newParts.indexOf(pending));
}

// Thumbnails that did not load, by URL: the frame falls back to an icon. A new
// part has none until the server draws it.
const thumbFailed = new SvelteSet<string>();

/** Fall back to the icon, unless the source is merely being swapped. */
function onThumbError(event: Event, url: string): void {
    if (!(event.currentTarget as HTMLImageElement).getAttribute('src')) return;
    thumbFailed.add(url);
}

/** A part's label and instruments, as compared with what the server has. */
function partState(p: {
    label: string | null;
    instrumentIds: string[];
    instrumentKinds?: string[];
}): string {
    return JSON.stringify([
        (p.label ?? '').trim(),
        [...p.instrumentIds].sort(),
        [...(p.instrumentKinds ?? [])].sort(),
    ]);
}

/** The piece as the API returns it, after an edit or on its own. */
interface ServerPiece {
    title: string;
    can_edit: boolean;
    composer: string | null;
    notes: string | null;
    /** Absent from an older server's answer. */
    duration_seconds?: number | null;
    is_active: boolean;
    arrangers: Arranger[];
    parts: Part[];
    attachments?: Attachment[];
}

/** A duration as the field shows it: empty when there is none. */
function durationField(seconds: number | null | undefined): string {
    return seconds ? formatDuration(seconds) : '';
}

/** What the server holds, in the terms the page compares. */
function baselineOf(piece: ServerPiece) {
    return {
        title: piece.title.trim(),
        composer: (piece.composer ?? '').trim(),
        notes: (piece.notes ?? '').trim(),
        duration: piece.duration_seconds ?? null,
        isActive: piece.is_active,
        arrangers: serializeArrangers(piece.arrangers),
        parts: new Map(
            piece.parts.map((p) => [
                p.id,
                partState({ label: p.label, instrumentIds: p.instrument_ids }),
            ]),
        ),
    };
}

/** What the server holds, as last seen. Each save sends only what differs
 *  from it, so a field that cannot be saved yet holds back nothing else. */
let saved = $state.raw(untrack(() => baselineOf(data.piece as ServerPiece)));

/** One field that differs from the server. */
interface Change {
    field: string;
    /** Its value as a string, to tell when it changes again. */
    value: string;
    /** Whether it can be sent yet. */
    ready: boolean;
}

/**
 * What differs from the server, in page order. Not ready yet: an empty
 * title, a part without an instrument, and removing the last part before
 * another one can replace it.
 */
function changes(): Change[] {
    const list: Change[] = [];
    const typedTitle = title.trim();
    if (typedTitle !== saved.title)
        list.push({
            field: 'title',
            value: typedTitle,
            ready: typedTitle !== '',
        });
    const typedComposer = composer.trim();
    if (typedComposer !== saved.composer)
        list.push({ field: 'composer', value: typedComposer, ready: true });
    const typedNotes = notes.trim();
    if (typedNotes !== saved.notes)
        list.push({ field: 'notes', value: typedNotes, ready: true });
    // An invalid duration is not sent until it is fixed.
    if (!durationTyped.valid)
        list.push({
            field: 'duration',
            value: durationText.trim(),
            ready: false,
        });
    else if (durationTyped.seconds !== saved.duration)
        list.push({
            field: 'duration',
            value: String(durationTyped.seconds ?? ''),
            ready: true,
        });
    if (isActive !== saved.isActive)
        list.push({ field: 'active', value: String(isActive), ready: true });
    const credits = serializeArrangers(arrangers);
    if (credits !== saved.arrangers)
        list.push({ field: 'arrangers', value: credits, ready: true });
    if (removedIds.length > 0) {
        const readyNew = newParts.filter(
            (p) => p.instrumentIds.length + p.instrumentKinds.length > 0,
        );
        list.push({
            field: 'parts',
            // With the parts the server holds, so a removal refused for
            // leaving none gets another go once a new part is saved.
            value: `${removedIds.join()}|${saved.parts.size}`,
            ready: saved.parts.size - removedIds.length + readyNew.length > 0,
        });
    }
    for (const p of existingParts) {
        const state = partState(p);
        if (state !== saved.parts.get(p.id))
            list.push({
                field: `part:${p.id}`,
                value: state,
                ready: p.instrumentIds.length + p.instrumentKinds.length > 0,
            });
    }
    for (const p of newParts)
        list.push({
            field: `new:${p.key}`,
            value: partState(p),
            ready: p.instrumentIds.length + p.instrumentKinds.length > 0,
        });
    if (newAttachments.length > 0 || removedAttachmentIds.length > 0)
        list.push({
            field: 'attachments',
            value: JSON.stringify([
                newAttachments.map((f) => f.name),
                removedAttachmentIds,
            ]),
            ready: true,
        });
    return list;
}

/** Build the save of what can be sent now; new files go up with it. */
function prepare(include: (field: string) => boolean): SaveBatch | null {
    const pendingNow = changes();
    const ready = new Set(
        pendingNow
            .filter((c) => c.ready && include(c.field))
            .map((c) => c.field),
    );
    if (ready.size === 0) return null;
    const sent: Snapshot = {
        parts: newParts.filter((p) => ready.has(`new:${p.key}`)),
        attachments: ready.has('attachments') ? [...newAttachments] : [],
        held: new Set(
            pendingNow.map((c) => c.field).filter((field) => !ready.has(field)),
        ),
        title: title.trim(),
        composer: composer.trim(),
        notes: notes.trim(),
        duration: durationText.trim(),
        isActive,
        arrangers: serializeArrangers(arrangers),
        partStates: new Map(existingParts.map((p) => [p.id, partState(p)])),
    };
    const sentParts = sent.parts;
    const sentAttachments = sent.attachments;

    const formData = new FormData();
    // Only what changed: a title or composer left out stays as it is, even if
    // someone else changed it meanwhile. An empty composer removes it.
    formData.append('partial', 'true');
    if (ready.has('title')) formData.append('title', title.trim());
    if (ready.has('composer')) formData.append('composer', composer.trim());
    if (ready.has('notes')) formData.append('notes', notes.trim());
    // Empty removes the duration.
    if (ready.has('duration') && durationTyped.valid)
        formData.append(
            'duration_seconds',
            String(durationTyped.seconds ?? ''),
        );
    if (ready.has('active')) formData.append('is_active', String(isActive));
    if (ready.has('arrangers'))
        formData.append('arrangers', serializeArrangers(arrangers));
    if (ready.has('parts'))
        for (const id of removedIds) formData.append('remove_part_ids', id);
    formData.append(
        'part_updates',
        JSON.stringify(
            existingParts
                .filter((p) => ready.has(`part:${p.id}`))
                .map((p) => ({
                    id: p.id,
                    label: p.label.trim() || null,
                    instrument_ids: [...p.instrumentIds],
                    instrument_kinds: [...p.instrumentKinds],
                })),
        ),
    );
    formData.append(
        'new_parts_meta',
        JSON.stringify(
            sentParts.map((p) => ({
                instrument_ids: [...p.instrumentIds],
                instrument_kinds: [...p.instrumentKinds],
                label: p.label.trim() || null,
            })),
        ),
    );
    for (const p of sentParts) formData.append('files', p.file);
    if (ready.has('attachments')) {
        for (const id of removedAttachmentIds)
            formData.append('remove_attachment_ids', id);
        for (const f of sentAttachments) formData.append('attachments', f);
    }

    const sentKinds = [...sentParts, ...existingParts].some(
        (p) => p.instrumentKinds.length > 0,
    );

    return {
        fields: [...ready],
        run: async () => {
            if (sentParts.length || sentAttachments.length) upload.start();
            try {
                const response = await apiUpload(
                    `/api/fanfare/${page.params.slug}/pieces/${pieceId}`,
                    formData,
                    { method: 'PATCH', onProgress: upload.report },
                );
                if (!response.ok) {
                    const reason = await refusal(response);
                    await resync(sent);
                    return reason;
                }
                const server = await response.json();
                // A kind sent for the first time is an instrument of the band
                // by now, off the line-up: the band context has to list it.
                if (sentKinds)
                    await refreshFanfareContext(page.params.slug as string);
                syncFrom(server, sent);
                // An arranger who took their own credit off can no longer edit
                // the piece: what they would change next would be refused.
                if (server.can_edit === false) {
                    saver.release();
                    toaster.info({
                        description: m.partitions_noLongerEditor(),
                    });
                    goto(`/fanfare/${data.fanfare.slug}/partitions/${pieceId}`);
                }
            } catch (error) {
                await resync(sent);
                throw error;
            } finally {
                upload.reset();
            }
            // The lists and the cached detail, which would otherwise be served
            // stale from within their freshness window. The offline library is
            // told once, when the page is left, rather than after every field.
            invalidateSection('pieces', 'piece');
            // The setlists list a tune by its title and composer, and add up
            // its duration, as does an event's page for its setlists.
            if (['title', 'composer', 'duration'].some((f) => ready.has(f)))
                invalidateSection('setlists', 'setlist');
            if (ready.has('duration'))
                queryClient.invalidateQueries({ queryKey: ['event'] });
            savedSomething = true;
            return null;
        },
    };
}

/**
 * After a failed save, read what the server has. The request may have gone
 * through with its answer lost: sending the same removal again would then be
 * refused, and the same files would go up twice.
 */
async function resync(sent: Snapshot) {
    try {
        const response = await apiFetch(
            `/api/fanfare/${page.params.slug}/pieces/${pieceId}`,
        );
        if (response.ok) syncFrom(await response.json(), sent);
    } catch {
        // Still unknown: the next save reads it again.
    }
}

/** What the page held when a save went out. */
interface Snapshot {
    /** The new parts and attachments it carried. */
    parts: PendingPart[];
    attachments: File[];
    /** The fields that differed from the server but stayed behind. */
    held: Set<string>;
    title: string;
    composer: string;
    notes: string;
    duration: string;
    isActive: boolean;
    arrangers: string;
    partStates: Map<string, string>;
}

/**
 * Take the server's piece as the new baseline. Files it now holds become
 * existing parts and attachments; what it no longer holds leaves the page.
 *
 * A field left as it was when the save went out takes the server's value:
 * how the server stored it, or what someone else changed meanwhile. Sending
 * the old value back would undo their change. A field changed since, or held
 * back, keeps what the user put in it.
 */
function syncFrom(server: ServerPiece, sent: Snapshot) {
    const untouched = (field: string, now: string, then: string) =>
        !sent.held.has(field) && now === then;
    if (untouched('title', title.trim(), sent.title)) title = server.title;
    if (untouched('composer', composer.trim(), sent.composer))
        composer = server.composer ?? '';
    if (untouched('notes', notes.trim(), sent.notes))
        notes = server.notes ?? '';
    // Also writes "4.30" the way it reads: "4:30".
    if (untouched('duration', durationText.trim(), sent.duration))
        durationText = durationField(server.duration_seconds);
    if (untouched('active', String(isActive), String(sent.isActive)))
        isActive = server.is_active;
    if (untouched('arrangers', serializeArrangers(arrangers), sent.arrangers))
        arrangers = server.arrangers;
    for (const part of existingParts) {
        const stored = server.parts.find((p) => p.id === part.id);
        const then = sent.partStates.get(part.id) ?? '';
        if (stored && untouched(`part:${part.id}`, partState(part), then)) {
            part.label = stored.label ?? '';
            part.instrumentIds = [...stored.instrument_ids];
            part.instrumentKinds = [];
        }
    }
    adoptCreated(server, sent.parts, sent.attachments);
    saved = baselineOf(server);
    const parts = new Set(server.parts.map((p) => p.id));
    existingParts = existingParts.filter((p) => parts.has(p.id));
    removedIds = removedIds.filter((id) => parts.has(id));
    const files = new Set((server.attachments ?? []).map((a) => a.id));
    existingAttachments = existingAttachments.filter((a) => files.has(a.id));
    removedAttachmentIds = removedAttachmentIds.filter((id) => files.has(id));
    // A file turning into an existing part is not a change of the user's:
    // it must not send a text field still being typed in.
    lastDiscrete = discreteState();
}

/**
 * Turn the files the server now holds into existing parts and attachments.
 * Each is matched by name first, then, for a name the server changed, with
 * what is left over in the order sent. Each keeps what was typed into it on
 * the way. One removed while it was going up is queued for removal.
 */
function adoptCreated(
    server: ServerPiece,
    sentParts: PendingPart[],
    sentAttachments: File[],
) {
    const createdParts = pairByName(
        sentParts,
        server.parts.filter((p) => !saved.parts.has(p.id)),
        (p) => p.file.name,
    );
    for (const [pending, created] of createdParts) {
        if (!newParts.includes(pending)) {
            removedIds.push(created.id);
            continue;
        }
        // The sheet open on the pending part stays on it.
        if (editing && 'key' in editing && editing.key === pending.key)
            editing = { id: created.id };
        existingParts.push({
            id: created.id,
            original_name: created.original_name,
            // Drawn in the background after the upload: asking for it now
            // would find nothing, and the frame would keep its icon for good.
            thumbnail_url: null,
            label: pending.label,
            // What was picked, typed on the way included. The kinds sent are
            // instruments of the band by now, once the context lists them.
            ...resolvedKinds(pending.instrumentIds, pending.instrumentKinds),
        });
    }
    const adopted = new Set(createdParts.map(([pending]) => pending));
    newParts = newParts.filter((p) => !adopted.has(p));

    const knownAttachments = new Set([
        ...existingAttachments.map((a) => a.id),
        ...removedAttachmentIds,
    ]);
    const createdAttachments = pairByName(
        sentAttachments,
        (server.attachments ?? []).filter((a) => !knownAttachments.has(a.id)),
        (f) => f.name,
    );
    for (const [file, created] of createdAttachments) {
        if (!newAttachments.includes(file)) {
            removedAttachmentIds.push(created.id);
            continue;
        }
        existingAttachments.push({
            id: created.id,
            original_name: created.original_name,
            content_type: created.content_type,
        });
    }
    const adoptedFiles = new Set(createdAttachments.map(([file]) => file));
    newAttachments = newAttachments.filter((f) => !adoptedFiles.has(f));
}

/** Pair what was sent with what the server created: same name first, then
 *  the rest in order (the server may have cleaned a name up). */
function pairByName<S, C extends { original_name: string }>(
    sent: S[],
    created: C[],
    nameOf: (item: S) => string,
): [S, C][] {
    const left = [...created];
    const pairs: [S, C][] = [];
    const unmatched: S[] = [];
    for (const item of sent) {
        const index = left.findIndex((c) => c.original_name === nameOf(item));
        if (index === -1) unmatched.push(item);
        else pairs.push([item, left.splice(index, 1)[0]]);
    }
    for (const item of unmatched) {
        const next = left.shift();
        if (next) pairs.push([item, next]);
    }
    return pairs;
}

let savedSomething = false;
// Tell the offline library once the page is left, if anything changed.
$effect(() => () => {
    if (savedSomething) bumpPieces();
});

/** The fields that differ from the server, with their value. Derived once
 *  per change, though every field's state reads it. */
const pending = $derived(
    Object.fromEntries(changes().map((c) => [c.field, c.value])),
);

const saver = new AutoSaver({
    prepare,
    pending: () => pending,
});

/**
 * The controls that save as soon as they change: everything but typed text.
 * Labels are not read at all, so typing one does not trigger a save.
 */
function discreteState(): string {
    const part = (name: string, ids: string[]) => [name, [...ids].sort()];
    return JSON.stringify([
        isActive,
        serializeArrangers(arrangers),
        existingParts.map((p) => part(p.original_name, p.instrumentIds)),
        newParts.map((p) => part(p.file.name, p.instrumentIds)),
        existingAttachments.map((a) => a.original_name),
        newAttachments.map((f) => f.name),
    ]);
}

let lastDiscrete = discreteState();
$effect(() => {
    const discrete = discreteState();
    if (discrete === lastDiscrete) return;
    lastDiscrete = discrete;
    untrack(() => saver.save());
});

// --- Delete ---
let showDeleteDialog = $state(false);

// No permission guard: the load already redirects when `can_edit` is false.
const headerActions: HeaderAction[] = [
    {
        icon: Trash2,
        label: m.partitions_delete(),
        onclick: () => {
            showDeleteDialog = true;
        },
    },
];

// A deleted piece leaves the list and the neighbours of the others.
const deleteMutation = createMutation(() => ({
    mutationFn: () =>
        writeDelete(`/api/fanfare/${page.params.slug}/pieces/${pieceId}`),
    meta: { invalidates: [['pieces'], ['piece']] },
    onSuccess: () => {
        // Also signals the offline keep-all library to reconcile.
        bumpPieces();
        return followUp(goto(`/fanfare/${page.params.slug}/partitions`));
    },
    // Not deleted: the page stays, guarded again.
    onError: () => saver.reclaim(),
}));

/** Delete the piece and go back to the list. Resolves to why it failed, for
 *  the dialog. */
async function handleDelete(): Promise<string | undefined> {
    if (writesBlocked()) return;
    if (deleteMutation.isPending) return;
    saver.release();
    try {
        await deleteMutation.mutateAsync();
    } catch (err) {
        return writeErrorMessage(err, m.partitions_failedToDelete);
    }
}
</script>

<svelte:head>
	<title>{m.partitions_editPiece()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.partitions_editPiece()} actions={headerActions} backHref={`/fanfare/${data.fanfare.slug}/partitions/${pieceId}`} />

<!-- No Save button: each change is saved on its own (see AutoSaver). If the
     browser submits the form on Enter, that saves rather than reloads.
     Offline, the whole form is read-only. -->
<form
	class="space-y-5"
	aria-busy={saver.busy}
	onsubmit={(e) => {
		e.preventDefault();
		durationLeft = true;
		saver.save();
	}}
>
	<fieldset disabled={$offline} class="space-y-5 min-w-0">
	<AutoSaveStatus {saver} />

	<!-- Side by side when there is room: two short fields. auto-fit, not a
	     breakpoint, as the pane's width does not follow the window's. -->
	<div class="grid gap-4 grid-cols-[repeat(auto-fit,minmax(12rem,1fr))]">
	<div class="space-y-1">
		<label class="label">
			<span class="field-label">{m.partitions_title()}</span>
			<input type="text" bind:value={title} required maxlength="200" class="input" aria-invalid={!title.trim() || !!saver.errorFor('title')} aria-describedby="title-note" onblur={() => saver.save()} />
		</label>
		{#if !title.trim()}
			<p id="title-note" class="text-xs text-error-600-400">{m.partitions_titleRequired()}</p>
		{:else}
			<FieldSaveState {saver} field="title" id="title-note" />
		{/if}
	</div>

	<div class="space-y-1">
		<label class="label">
			<span class="field-label">{m.partitions_composer()} <span class="text-surface-400 font-normal">— {m.partitions_optional()}</span></span>
			<input type="text" bind:value={composer} maxlength="200" class="input" placeholder={m.partitions_composerPlaceholder()} aria-invalid={!!saver.errorFor('composer')} aria-describedby="composer-note" onblur={() => saver.save()} />
		</label>
		<FieldSaveState {saver} field="composer" id="composer-note" />
	</div>
	</div>

	<div class="space-y-1">
		<label class="label">
			<span class="field-label">{m.partitions_duration()} <span class="text-surface-400 font-normal">— {m.partitions_optional()}</span></span>
			<!-- A numeric keypad with a separator is enough: a dot or a comma
			     reads as the colon. -->
			<input type="text" inputmode="decimal" autocomplete="off" bind:value={durationText} class="input w-28 tabular-nums" placeholder="m:ss" aria-invalid={(durationLeft && !durationTyped.valid) || !!saver.errorFor('duration')} aria-describedby="duration-note" oninput={() => (durationLeft = false)} onblur={leaveDuration} />
		</label>
		{#if durationLeft && !durationTyped.valid}
			<p id="duration-note" class="text-xs text-error-600-400">{m.partitions_durationInvalid()}</p>
		{:else if saver.errorFor('duration') || (saver.slow && saver.saving.includes('duration'))}
			<FieldSaveState {saver} field="duration" id="duration-note" />
		{:else}
			<p id="duration-note" class="text-xs text-surface-600-400">{m.partitions_durationHint()}</p>
		{/if}
	</div>

	<div class="space-y-1">
		<div class="label">
			<label for="piece-notes" class="field-label">{m.partitions_notes()} <span class="text-surface-400 font-normal">— {m.partitions_optional()}</span></label>
			<RichTextArea id="piece-notes" bind:value={notes} maxlength={5000} rows={8} class="input" aria-invalid={!!saver.errorFor('notes')} aria-describedby="notes-note" onblur={() => saver.save()} />
		</div>
		<FieldSaveState {saver} field="notes" id="notes-note" />
	</div>

	<div class="space-y-1">
		<!-- On when archived: the API keeps the opposite, `is_active`. -->
		<Switch
			checked={!isActive}
			onCheckedChange={(e) => (isActive = !e.checked)}
			class="flex items-center justify-between gap-3"
		>
			<Switch.Label class="text-sm font-medium">{m.partitions_archived()}</Switch.Label>
			<Switch.Control>
				<Switch.Thumb />
			</Switch.Control>
			<Switch.HiddenInput aria-describedby="active-hint" />
		</Switch>
		<p id="active-hint" class="text-xs text-surface-600-400">{m.partitions_archivedHint()}</p>
		<FieldSaveState {saver} field="active" />
	</div>

	<div class="space-y-1">
		<ArrangerField bind:value={arrangers} members={musicians} />
		<FieldSaveState {saver} field="arrangers" />
	</div>
	</fieldset>

	<!-- Outside the read-only fieldset: offline a part can still be opened to
	     read its desks and label. Its sheet is read-only on its own. -->
	<div class="space-y-3">
		<span class="field-label">{m.partitions_parts()}</span>
		{#if existingParts.length + newParts.length === 0}
			<p class="text-xs text-warning-700-300">{m.partitions_partRequired()}</p>
		{/if}
		<FieldSaveState {saver} field="parts" />

		<!-- One line per part: its desks, its file. Tapping it opens a sheet to
		     change them, so the band's desks are not all listed under each part. -->
		<ul aria-label={m.partitions_parts()} class="divide-y divide-surface-200-800">
			{#each existingParts as part (part.id)}
				{@const desks = partTitle(part)}
				{@const missing = desks === ''}
				{@const failed = !!saver.errorFor(`part:${part.id}`)}
				<li>
					<button type="button" aria-haspopup="dialog" onclick={() => (editing = { id: part.id })} class="row-press relative flex w-full items-center gap-3 rounded-lg px-1 py-2 text-left">
						{@render pageThumb(part.thumbnail_url, 'w-8')}
						<span class="min-w-0 flex-1">
							<span class="block truncate text-sm font-medium {failed ? 'text-error-600-400' : missing ? 'text-warning-700-300' : ''}">{missing ? m.partitions_pickInstrument() : desks}</span>
							<span class="block truncate text-xs text-surface-400">{partDetail(desks, part.label, part.original_name)}</span>
						</span>
						<ChevronRight size={18} class="shrink-0 text-surface-400" />
					</button>
					<FieldSaveState {saver} field={`part:${part.id}`} />
				</li>
			{/each}
			{#each newParts as part (part.key)}
				{@const desks = partTitle(part)}
				{@const missing = desks === ''}
				{@const failed = !!saver.errorFor(`new:${part.key}`)}
				<li>
					<button type="button" aria-haspopup="dialog" onclick={() => (editing = { key: part.key })} class="row-press relative flex w-full items-center gap-3 rounded-lg px-1 py-2 text-left">
						{@render pageThumb(null, 'w-8')}
						<span class="min-w-0 flex-1">
							<span class="block truncate text-sm font-medium {failed ? 'text-error-600-400' : missing ? 'text-warning-700-300' : ''}">{missing ? m.partitions_pickInstrument() : desks}</span>
							<span class="flex min-w-0 gap-2 text-xs text-surface-400">
								<span class="truncate">{partDetail(desks, part.label, part.file.name)}</span>
								<span class="shrink-0">{formatBytes(part.file.size)}</span>
							</span>
						</span>
						<ChevronRight size={18} class="shrink-0 text-surface-400" />
					</button>
					<FieldSaveState {saver} field={`new:${part.key}`} />
				</li>
			{/each}
		</ul>

		<fieldset disabled={$offline} class="min-w-0">
		<FileDropzone
			accept="application/pdf"
			maxFiles={Number.POSITIVE_INFINITY}
			currentSize={selectedSize}
			hint={m.partitions_dropHint()}
			onFiles={addFiles}
		/>
		</fieldset>
	</div>

	<fieldset disabled={$offline} class="space-y-5 min-w-0">
	<div class="space-y-3">
		<span class="field-label">{m.partitions_attachments()}</span>

		{#each existingAttachments as att (att.id)}
			<div class="card preset-outlined-surface-200-800 p-3 flex items-center gap-2">
				<FileIcon size={16} class="text-surface-400 shrink-0" />
				<span class="text-sm font-medium truncate flex-1">{att.original_name}</span>
				<button type="button" class="p-1 hover:text-error-600-400 transition-colors" onclick={() => askRemoveAttachment(att.id)} aria-label={m.common_remove()}>
					<X size={14} />
				</button>
			</div>
		{/each}

		{#each newAttachments as file, i (file.name + i)}
			<div class="card preset-outlined-surface-200-800 p-3 flex items-center gap-2">
				<FileIcon size={16} class="text-surface-400 shrink-0" />
				<span class="text-sm font-medium truncate flex-1">{file.name}</span>
				<span class="text-xs text-surface-400 shrink-0">{formatBytes(file.size)}</span>
				<button type="button" class="p-1 hover:text-error-600-400 transition-colors" onclick={() => removeNewAttachment(i)} aria-label={m.common_remove()}>
					<X size={14} />
				</button>
			</div>
		{/each}

		<FieldSaveState {saver} field="attachments" />

		<FileDropzone
			maxFiles={Number.POSITIVE_INFINITY}
			imageMaxEdge={MAX_EDGE.attachment}
			currentSize={selectedSize}
			hint={m.partitions_attachmentsHint()}
			onFiles={addAttachments}
		/>
	</div>

	<UploadProgress tracker={upload} />
	</fieldset>
</form>

<!-- A part's first page, in a frame of the page's own proportions, or an icon
     until the server has drawn it. -->
{#snippet pageThumb(thumb: string | null, width: string)}
	<span class="grid {width} shrink-0 aspect-[1/1.414] place-items-center overflow-hidden rounded border border-surface-200-800 bg-surface-100-900" aria-hidden="true">
		{#if thumb && !thumbFailed.has(thumb)}
			<img use:offlineImage={apiUrl(thumb)} onerror={(event) => onThumbError(event, thumb)} alt="" class="size-full bg-white object-contain" />
		{:else}
			<FileText size={16} class="text-surface-400" />
		{/if}
	</span>
{/snippet}

<!-- The sheet of one part: its desks, its label, and the way to remove it. -->
<Sheet
	open={editing !== null}
	onclose={() => {
		editing = null;
		// The label field goes with the sheet, and a field taken away while it
		// has the focus is not always left: save what it holds now.
		saver.save();
	}}
>
	{#if editingPart}
		<!-- Offline nothing can be saved, so nothing can be changed. -->
		<fieldset disabled={$offline} class="flex flex-col gap-4 min-w-0">
			<div class="flex items-center gap-3 medium:pr-12">
				{@render pageThumb(editingExisting?.thumbnail_url ?? null, 'w-10')}
				<div class="min-w-0">
					<!-- Skeleton renders the title as a div; a dialog's title is a
					     heading, and screen readers navigate by those. -->
					<Dialog.Title role="heading" aria-level={2} class="text-base font-semibold break-words">
						{editingExisting?.original_name ?? editingNew?.file.name}
					</Dialog.Title>
					<p class="text-xs text-surface-500">{m.partitions_partHint()}</p>
				</div>
			</div>
			<PartInstrumentPicker lineUp={instruments} others={otherInstruments} bind:ids={editingPart.instrumentIds} bind:kinds={editingPart.instrumentKinds} />
			<label class="label">
				<span class="field-label">{m.partitions_partLabel()} <span class="text-surface-400 font-normal">— {m.partitions_optional()}</span></span>
				<input type="text" bind:value={editingPart.label} maxlength="200" class="input" placeholder={m.partitions_partLabelPlaceholder()} onblur={() => saver.save()} />
			</label>
			<button type="button" class="btn self-start -ml-3 text-error-600-400 hover:preset-tonal-error" onclick={removeEditing}>
				{m.partitions_removePart()}
			</button>
		</fieldset>
	{/if}
</Sheet>

<ConfirmDialog
	bind:open={showRemoveDialog}
	description={m.partitions_deletePartConfirm()}
	confirmLabel={m.common_remove()}
	onConfirm={confirmRemoveExisting}
/>

<ConfirmDialog
	bind:open={showRemoveAttachmentDialog}
	description={m.partitions_removeFileConfirm()}
	confirmLabel={m.common_remove()}
	onConfirm={confirmRemoveAttachment}
/>

<ConfirmDialog
	bind:open={showDeleteDialog}
	description={m.partitions_deleteConfirm()}
	confirmLabel={m.partitions_delete()}
	onConfirm={handleDelete}
/>
