<script lang="ts">
import { File as FileIcon, FileText, X } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import ArrangerField from '#lib/components/ArrangerField.svelte';
import FileDropzone from '#lib/components/FileDropzone.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PartInstrumentPicker from '#lib/components/PartInstrumentPicker.svelte';
import RichTextArea from '#lib/components/RichTextArea.svelte';
import UploadProgress from '#lib/components/UploadProgress.svelte';
import { parseDuration } from '#lib/duration.ts';
import { writeErrorMessage } from '#lib/errors.ts';
import { refreshFanfareContext } from '#lib/fanfare-context.ts';
import { formatBytes } from '#lib/format.ts';
import { MAX_EDGE } from '#lib/image-downscale.ts';
import { uploadForm } from '#lib/mutations/write.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    type Arranger,
    guessInstruments,
    type InstrumentOption,
    serializeArrangers,
} from '#lib/pieces.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { family, followUp } from '#lib/query.ts';
import { bumpPieces } from '#lib/stores/piecesVersion.ts';
import { totalSize } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const { data } = $props();

interface PendingPart {
    file: File;
    instrumentIds: string[];
    /** Catalog kinds the band has no instrument for yet, such as the conductor. */
    instrumentKinds: string[];
    label: string;
}

const instruments = $derived(data.instruments as InstrumentOption[]);
const otherInstruments = $derived(
    (data.other_instruments ?? []) as InstrumentOption[],
);

// Same key as the members master, so the roster is fetched once per band.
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

let title = $state('');
let composer = $state('');
let notes = $state('');
let durationText = $state('');
/** True once the duration field loses focus or the form is sent, false again
 *  on the next keystroke. The error for an invalid duration shows only then. */
let durationLeft = $state(false);
const durationTyped = $derived(parseDuration(durationText));
// Credited to whoever is filing it, and removable: in a band the two usually
// are the same person, and a default that can be taken off proposes rather
// than states. Worth getting right here: a credited member may then edit and
// delete the piece, as the board may.
// svelte-ignore state_referenced_locally
let arrangers = $state<Arranger[]>([
    { musician_id: data.musician.id, name: '', avatar: null },
]);
let parts: PendingPart[] = $state([]);
let attachments: File[] = $state([]);
let error = $state('');

const upload = new UploadTracker();

// Parts and attachments travel in one request, so the ceiling applies to their
// sum — a dropzone that only counted its own files would let the pair through.
const selectedSize = $derived(
    totalSize(parts.map((p) => p.file)) + totalSize(attachments),
);

function addFiles(newFiles: File[]) {
    for (const file of newFiles) {
        parts.push({
            file,
            ...guessedInstruments(file.name),
            label: '',
        });
    }
}

function removePart(index: number) {
    parts = parts.filter((_, i) => i !== index);
}

function addAttachments(newFiles: File[]) {
    for (const file of newFiles) attachments.push(file);
}

function removeAttachment(index: number) {
    attachments = attachments.filter((_, i) => i !== index);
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

const canSubmit = $derived(
    title.trim().length > 0 &&
        durationTyped.valid &&
        parts.length > 0 &&
        parts.every(
            (p) => p.instrumentIds.length + p.instrumentKinds.length > 0,
        ),
);

// A new piece shifts the prev/next links embedded in the other pieces'
// details, so both families are invalidated.
const createPiece = createMutation(() => ({
    mutationFn: (form: FormData) =>
        uploadForm<{ id: string }>(
            `/api/fanfare/${page.params.slug}/pieces`,
            form,
            upload,
        ),
    meta: { invalidates: [family('pieces'), family('piece')] },
    onSuccess: async (created) => {
        // Also signals the offline keep-all library to reconcile.
        bumpPieces();
        // A part for an instrument the band did not have added it: the band
        // context lists it before the piece shows its parts.
        if (parts.some((p) => p.instrumentKinds.length > 0))
            await refreshFanfareContext(page.params.slug as string);
        return followUp(
            goto(`/fanfare/${page.params.slug}/partitions/${created.id}`),
        );
    },
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.partitions_failedToSave);
    },
}));

/** Create the piece from the form. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    durationLeft = true;
    if (writesBlocked()) return;
    if (!canSubmit || createPiece.isPending) return;
    error = '';
    const formData = new FormData();
    formData.append('title', title.trim());
    if (composer.trim()) formData.append('composer', composer.trim());
    if (notes.trim()) formData.append('notes', notes.trim());
    if (durationTyped.valid && durationTyped.seconds)
        formData.append('duration_seconds', String(durationTyped.seconds));
    formData.append(
        'parts_meta',
        JSON.stringify(
            parts.map((p) => ({
                instrument_ids: p.instrumentIds,
                instrument_kinds: p.instrumentKinds,
                label: p.label.trim() || null,
            })),
        ),
    );
    for (const p of parts) formData.append('files', p.file);
    for (const f of attachments) formData.append('attachments', f);
    formData.append('arrangers', serializeArrangers(arrangers));
    createPiece.mutate(formData);
}
</script>

<svelte:head>
	<title>{m.partitions_newPiece()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.partitions_newPiece()} backHref={`/fanfare/${data.fanfare.slug}/partitions`} />

{#if instruments.length === 0}
	<p class="card preset-outlined-surface-200-800 p-4 text-sm text-surface-500">
		{m.partitions_noInstruments()}
	</p>
{:else}
	<form onsubmit={handleSubmit} class="space-y-5">
		<label class="label">
			<span class="field-label">{m.partitions_title()}</span>
			<input type="text" bind:value={title} required maxlength="200" class="input" placeholder={m.partitions_titlePlaceholder()} />
		</label>

		<label class="label">
			<span class="field-label">{m.partitions_composer()} <span class="text-surface-400 font-normal">— {m.partitions_optional()}</span></span>
			<input type="text" bind:value={composer} maxlength="200" class="input" placeholder={m.partitions_composerPlaceholder()} />
		</label>

		<div class="space-y-1">
			<label class="label">
				<span class="field-label">{m.partitions_duration()} <span class="text-surface-400 font-normal">— {m.partitions_optional()}</span></span>
				<input type="text" inputmode="decimal" autocomplete="off" bind:value={durationText} class="input w-28 tabular-nums" placeholder="m:ss" aria-invalid={durationLeft && !durationTyped.valid} aria-describedby="duration-note" oninput={() => (durationLeft = false)} onblur={() => (durationLeft = true)} onkeydown={(e) => (durationLeft ||= e.key === 'Enter')} />
			</label>
			{#if durationLeft && !durationTyped.valid}
				<p id="duration-note" class="text-xs text-error-600-400">{m.partitions_durationInvalid()}</p>
			{:else}
				<p id="duration-note" class="text-xs text-surface-600-400">{m.partitions_durationHint()}</p>
			{/if}
		</div>

		<div class="label">
			<label for="piece-notes" class="field-label">{m.partitions_notes()} <span class="text-surface-400 font-normal">— {m.partitions_optional()}</span></label>
			<RichTextArea id="piece-notes" bind:value={notes} maxlength={5000} rows={8} class="input" />
		</div>

		<ArrangerField bind:value={arrangers} members={musicians} />

		<div class="space-y-3">
			<span class="field-label">{m.partitions_parts()}</span>

			{#each parts as part, i (part.file.name + i)}
				{@const missing = part.instrumentIds.length + part.instrumentKinds.length === 0}
				<div class="card p-3 space-y-3 {missing ? 'preset-outlined-warning-500' : 'preset-outlined-surface-200-800'}">
					<div class="flex items-center gap-2">
						<FileText size={16} class="text-surface-400 shrink-0" />
						<span class="text-sm font-medium truncate flex-1">{part.file.name}</span>
						<span class="text-xs text-surface-400 shrink-0">{formatBytes(part.file.size)}</span>
						<button type="button" class="p-1 hover:text-error-600-400 transition-colors" onclick={() => removePart(i)} aria-label={m.common_remove()}>
							<X size={14} />
						</button>
					</div>

					<input type="text" bind:value={part.label} maxlength="200" class="input text-sm" placeholder={m.partitions_partLabelPlaceholder()} />

					<PartInstrumentPicker lineUp={instruments} others={otherInstruments} bind:ids={parts[i].instrumentIds} bind:kinds={parts[i].instrumentKinds} />

					{#if missing}
						<p class="text-xs text-warning-700-300">{m.partitions_pickInstrument()}</p>
					{/if}
				</div>
			{/each}

			<FileDropzone
				accept="application/pdf"
				maxFiles={Number.POSITIVE_INFINITY}
				currentSize={selectedSize}
				hint={m.partitions_dropHint()}
				onFiles={addFiles}
			/>
		</div>

		<div class="space-y-3">
			<span class="field-label">{m.partitions_attachments()}</span>

			{#each attachments as file, i (file.name + i)}
				<div class="card preset-outlined-surface-200-800 p-3 flex items-center gap-2">
					<FileIcon size={16} class="text-surface-400 shrink-0" />
					<span class="text-sm font-medium truncate flex-1">{file.name}</span>
					<span class="text-xs text-surface-400 shrink-0">{formatBytes(file.size)}</span>
					<button type="button" class="p-1 hover:text-error-600-400 transition-colors" onclick={() => removeAttachment(i)} aria-label={m.common_remove()}>
						<X size={14} />
					</button>
				</div>
			{/each}

			<FileDropzone
				maxFiles={Number.POSITIVE_INFINITY}
				imageMaxEdge={MAX_EDGE.attachment}
				currentSize={selectedSize}
				hint={m.partitions_attachmentsHint()}
				onFiles={addAttachments}
			/>
		</div>

		{#if error}
			<p class="text-error-600-400 text-sm" role="alert">{error}</p>
		{/if}

		<UploadProgress tracker={upload} />

		<div class="flex gap-3 border-t border-surface-200-800 pt-5">
			<button use:writeGuard type="submit" class="btn preset-filled-primary-500 flex-1" disabled={!canSubmit || createPiece.isPending}>
				{createPiece.isPending ? m.partitions_creating() : m.partitions_createPiece()}
			</button>
		</div>
	</form>
{/if}
