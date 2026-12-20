<script lang="ts">
import { FileText, Paperclip, Trash2, X } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import { apiUrl } from '#lib/api.ts';
import ClaimantField from '#lib/components/ClaimantField.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import type { PickableEvent } from '#lib/components/EventPickerField.svelte';
import EventPickerField from '#lib/components/EventPickerField.svelte';
import ExpenseCategoryField from '#lib/components/ExpenseCategoryField.svelte';
import FileDropzone from '#lib/components/FileDropzone.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import RichTextArea from '#lib/components/RichTextArea.svelte';
import UploadProgress from '#lib/components/UploadProgress.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { NO_EVENT, purchaseDayInput } from '#lib/expenses.ts';
import { formatBytes } from '#lib/format.ts';
import { MAX_EDGE, RECEIPT_QUALITY } from '#lib/image-downscale.ts';
import {
    deleteExpenseOptions,
    updateExpenseOptions,
} from '#lib/mutations/expenses.ts';
import { FailedImages } from '#lib/offline/failed-images.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import { offlineImage } from '#lib/offline/image.ts';
import * as m from '#lib/paraglide/messages.js';
import { apiQuery, qk } from '#lib/query.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { toaster } from '#lib/toast.ts';
import { totalSize } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let { data } = $props();
const failedImages = new FailedImages();

const fanfareSlug = $derived(data.fanfare.slug);
const expenseId = $derived(page.params.expenseId as string);

let categoryId = $state(data.expense.category?.id ?? '');
let amount = $state((data.expense.amount / 100).toFixed(2));
let eventId = $state(data.expense.event_id ?? NO_EVENT);
// The day of a purchase outside any event.
let spentOn = $state(purchaseDayInput(data.expense));
let comment = $state(data.expense.comment ?? '');
let error = $state('');
// The picker is a button, not a <select>, so `required` no longer holds the
// submit back — the check below does.
let eventMissing = $state(false);
// Only the board chooses whom a claim is paid back to, settled or not. Empty
// stands for the board member filling the form, as in the new claim form.
const canChangeMusician = $derived(data.musician.is_board);
let musicianId = $state(
    data.expense.musician_id === data.musician.id
        ? ''
        : data.expense.musician_id,
);

interface ExistingAttachment {
    id: string;
    filename: string;
    original_name: string;
    content_type: string;
}

let existing: ExistingAttachment[] = $state([
    ...(data.expense.attachments ?? []),
]);
let removedIds: string[] = $state([]);
let files: File[] = $state([]);

const maxFileSize = $derived(data.fanfare.max_attachment_size ?? 10_485_760);
const totalAttachments = $derived(existing.length + files.length);

const upload = new UploadTracker();

function removeFile(index: number) {
    files = files.filter((_, i) => i !== index);
}

function removeExisting(id: string) {
    removedIds = [...removedIds, id];
    existing = existing.filter((a) => a.id !== id);
}

// Event picker: same key as the new-expense page, so the two share one cache
// entry instead of each refetching the whole band's events.
const eventsQuery = createQuery(() => ({
    queryKey: qk.events(page.params.slug as string, {
        picker: 'all',
        limit: 100,
    }),
    queryFn: () =>
        apiQuery<{ items: PickableEvent[] }>(
            `/api/fanfare/${page.params.slug}/events?filter=all&limit=100`,
        ),
}));
const events = $derived(eventsQuery.data?.items ?? []);

// The cached detail we go back to is refreshed with the lists, or it would be
// served stale within its freshness window.
const updateExpense = createMutation(() => ({
    ...updateExpenseOptions(fanfareSlug, expenseId, upload, () =>
        goto(`/fanfare/${fanfareSlug}/expenses/${expenseId}`),
    ),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.expenses_failedToUpdate);
    },
}));

/** Save the claim from the form. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (writesBlocked()) return;
    eventMissing = !eventId;
    if (eventMissing) return;
    if (updateExpense.isPending || deleteExpense.isPending) return;
    error = '';
    const amountCents = Math.round(Number.parseFloat(amount) * 100);
    if (Number.isNaN(amountCents) || amountCents < 1) {
        error = m.expenses_failedToUpdate();
        return;
    }
    const formData = new FormData();
    // Always sent, empty for none: leaving it out keeps the claim's category,
    // which only clients from before categories rely on.
    formData.append('category_id', categoryId);
    formData.append('amount', String(amountCents));
    if (eventId === NO_EVENT) {
        formData.append('spent_on', spentOn);
    } else {
        formData.append('event_id', eventId);
    }
    if (comment) formData.append('comment', comment);
    // Sent only when changed here: sending the musician the page loaded with
    // would undo a change another board member made meanwhile.
    const chosen = musicianId || data.musician.id;
    if (canChangeMusician && chosen !== data.expense.musician_id) {
        formData.append('musician_id', chosen);
    }
    for (const id of removedIds) {
        formData.append('remove_attachment_ids', id);
    }
    for (const file of files) {
        formData.append('files', file);
    }
    updateExpense.mutate(formData);
}

// --- Delete ---
// Same predicate as the detail's Edit action: board members may delete any
// claim, an owner only their own while it is still pending.
const canDelete = $derived(
    data.musician.is_board ||
        (data.expense.musician_id === data.musician.id &&
            data.expense.status === 'PENDING'),
);

let showDeleteDialog = $state(false);

const headerActions: HeaderAction[] = $derived(
    canDelete
        ? [
              {
                  icon: Trash2,
                  label: m.expenses_delete(),
                  onclick: () => {
                      showDeleteDialog = true;
                  },
              },
          ]
        : [],
);

// The delete starts from the header: a failure shows in its dialog rather
// than under the form.
const deleteExpense = createMutation(() =>
    deleteExpenseOptions(fanfareSlug, expenseId, () =>
        goto(`/fanfare/${fanfareSlug}/expenses`),
    ),
);

/** Delete the claim and go back to the list. Resolves to why it failed, for
 *  the dialog. */
async function handleDelete(): Promise<string | undefined> {
    if (writesBlocked()) return;
    // Not while a save is under way: it would land on a deleted claim.
    if (deleteExpense.isPending || updateExpense.isPending) return;
    try {
        await deleteExpense.mutateAsync();
    } catch (err) {
        return writeErrorMessage(err, m.expenses_failedToDelete);
    }
}
</script>

<svelte:head>
    <title>{m.expenses_editExpense()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.expenses_editExpense()} actions={headerActions} backHref={`/fanfare/${fanfareSlug}/expenses/${expenseId}`} />

<section class="space-y-4">
    <form onsubmit={handleSubmit} class="space-y-4">
        <div class="space-y-1">
            <EventPickerField
                {events}
                value={eventId}
                invalid={eventMissing}
                allowNone
                onpick={(id) => { eventId = id; eventMissing = false; }}
            />
            {#if eventMissing}
                <p class="text-error-600-400 text-xs" role="alert">{m.common_fieldRequired()}</p>
            {/if}
        </div>

        {#if eventId === NO_EVENT}
            <label class="label">
                <span class="field-label">{m.expenses_spentOn()}</span>
                <input type="date" bind:value={spentOn} required class="input" />
            </label>
        {/if}

        {#if canChangeMusician}
            <ClaimantField
                slug={data.fanfare.slug}
                selfId={data.musician.id}
                value={musicianId}
                keepId={data.expense.musician_id}
                keepName={data.expense.musician_name}
                onpick={(id) => { musicianId = id; }}
            />
        {/if}

        <label class="label">
            <span class="field-label">{m.expenses_amount()}</span>
            <input
                type="number"
                step="0.01"
                min="0.01"
                bind:value={amount}
                required
                class="input"
                inputmode="decimal"
            />
        </label>

        <ExpenseCategoryField
            slug={data.fanfare.slug}
            value={categoryId}
            current={data.expense.category}
            onpick={(id) => { categoryId = id; }}
        />

        <div class="label">
            <label for="expense-comment" class="field-label">{m.expenses_comment()}</label>
            <RichTextArea
                id="expense-comment"
                bind:value={comment}
                class="input"
                rows={5}
                maxlength={2000}
                placeholder={m.expenses_commentPlaceholder()}
            />
        </div>

        <div class="space-y-2">
            <span class="field-label">{m.expenses_attachments()}</span>

            {#if existing.length > 0 || files.length > 0}
                <div class="space-y-1">
                    {#each existing as att (att.id)}
                        <div class="flex items-center gap-2 text-sm card preset-outlined-surface-200-800 px-3 py-2">
                            {#if att.content_type?.startsWith('image/') && !failedImages.has(att.id)}
                                <img use:offlineImage={apiUrl(att.filename)} onerror={failedImages.onerror(att.id)} alt={att.original_name} class="w-8 h-8 rounded object-cover shrink-0" />
                            {:else}
                                <FileText size={14} class="text-surface-400 shrink-0" />
                            {/if}
                            <span class="truncate flex-1">{att.original_name}</span>
                            <button
                                type="button"
                                class="p-1 hover:text-error-600-400 transition-colors"
                                onclick={() => removeExisting(att.id)}
                                aria-label="Remove"
                            >
                                <X size={14} />
                            </button>
                        </div>
                    {/each}
                    {#each files as file, i}
                        <div class="flex items-center gap-2 text-sm card preset-outlined-surface-200-800 px-3 py-2">
                            <Paperclip size={14} class="text-surface-400 shrink-0" />
                            <span class="truncate flex-1">{file.name}</span>
                            <span class="text-xs text-surface-400 shrink-0">{formatBytes(file.size)}</span>
                            <button
                                type="button"
                                class="p-1 hover:text-error-600-400 transition-colors"
                                onclick={() => removeFile(i)}
                                aria-label="Remove"
                            >
                                <X size={14} />
                            </button>
                        </div>
                    {/each}
                </div>
            {/if}

            {#if totalAttachments < 10}
                <FileDropzone
                    accept="image/jpeg,image/png,image/webp,image/gif,application/pdf"
                    maxFiles={10 - totalAttachments}
                    {maxFileSize}
                    imageMaxEdge={MAX_EDGE.receipt}
                    imageQuality={RECEIPT_QUALITY}
                    currentSize={totalSize(files)}
                    camera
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
                disabled={updateExpense.isPending || deleteExpense.isPending}
            >
                {updateExpense.isPending ? m.expenses_saving() : m.common_save()}
            </button>
        </div>
    </form>

</section>

<ConfirmDialog
    bind:open={showDeleteDialog}
    description={m.expenses_deleteConfirm()}
    confirmLabel={m.expenses_delete()}
    onConfirm={handleDelete}
/>
