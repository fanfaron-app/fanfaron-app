<script lang="ts">
import { Paperclip, X } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import { overlaysSettled } from '#lib/close-on-back.svelte.ts';
import ClaimantField from '#lib/components/ClaimantField.svelte';
import type { PickableEvent } from '#lib/components/EventPickerField.svelte';
import EventPickerField from '#lib/components/EventPickerField.svelte';
import ExpenseCategoryField from '#lib/components/ExpenseCategoryField.svelte';
import FileDropzone from '#lib/components/FileDropzone.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import RichTextArea from '#lib/components/RichTextArea.svelte';
import UploadProgress from '#lib/components/UploadProgress.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { NO_EVENT, todayInput } from '#lib/expenses.ts';
import { formatBytes } from '#lib/format.ts';
import { MAX_EDGE, RECEIPT_QUALITY } from '#lib/image-downscale.ts';
import { createExpenseOptions } from '#lib/mutations/expenses.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { apiQuery, qk } from '#lib/query.ts';
import { toaster } from '#lib/toast.ts';
import { totalSize } from '#lib/upload.ts';
import { UploadTracker } from '#lib/upload-progress.svelte.ts';
import { afterNavigate, goto } from '$app/navigation';
import { page } from '$app/state';

let { data } = $props();

let categoryId = $state('');
let amount = $state('');
let eventId = $state(page.url.searchParams.get('event') ?? '');
// The day of a purchase outside any event.
let spentOn = $state(todayInput());
let musicianId = $state(page.url.searchParams.get('musician') ?? '');
let comment = $state('');
let files: File[] = $state([]);
let error = $state('');
// The picker is a button, not a <select>, so `required` no longer holds the
// submit back — the check below does.
let eventMissing = $state(false);

const maxFileSize = $derived(data.fanfare.max_attachment_size ?? 10_485_760);

const upload = new UploadTracker();

// Back returns to wherever we came from: the musician's expense page when
// launched from there (the ?musician param, not the editable select), else the
// section root.
const fromMusician = $derived(page.url.searchParams.get('musician'));
const backHref = $derived(
    fromMusician
        ? `/fanfare/${data.fanfare.slug}/expenses/by-musician/${fromMusician}`
        : `/fanfare/${data.fanfare.slug}/expenses`,
);

// Event picker: same key as the expense edit page, so the two share one cache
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

function removeFile(index: number) {
    files = files.filter((_, i) => i !== index);
}

// The entry below the form is the page that opened it. That holds only when
// a link or goto opened the form from another page. It does not hold after a
// first load, a back or forward, or a switch of band on the form.
let openedInApp = $state(false);
afterNavigate(({ from, to, type }) => {
    // Only the arrival counts, not a later change of this form's query.
    if (from?.url?.pathname === to?.url?.pathname) return;
    openedInApp =
        (type === 'link' || type === 'goto') &&
        from?.route?.id !== to?.route?.id;
});

// Set once the claim is filed, so the form cannot be sent twice on the way out.
let leaving = $state(false);

const createExpense = createMutation(() => ({
    ...createExpenseOptions(page.params.slug as string, upload, (created) => {
        // Hand the new claim the tab it was filed from, so its back link
        // returns to that musician rather than to the bare directory.
        const view = fromMusician ? '?view=musician' : '';
        const claimHref = `/fanfare/${page.params.slug}/expenses/${created.id}${view}`;
        // A success toast lasts 2 s by default: too short to reach its button.
        toaster.success({
            description: m.expenses_submitted(),
            duration: 8000,
            action: {
                label: m.expenses_viewClaim(),
                onClick: () => goto(claimHref),
            },
        });
        leaving = true;
        return backToOpener().catch((err: unknown) => {
            leaving = false;
            throw err;
        });
    }),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.expenses_failedToCreate);
    },
}));

/** Go back to the page that opened the form. Going back, rather than to its
 *  address, takes the form out of the history. */
async function backToOpener(): Promise<void> {
    // A sheet closed just before keeps its history entry for a moment.
    await overlaysSettled();
    if (openedInApp) history.back();
    else await goto(backHref, { replace: true });
}

/** File the claim from the form. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (writesBlocked()) return;
    eventMissing = !eventId;
    if (eventMissing) return;
    error = '';
    const amountCents = Math.round(Number.parseFloat(amount) * 100);
    if (Number.isNaN(amountCents) || amountCents < 1) {
        error = m.expenses_failedToCreate();
        return;
    }
    const formData = new FormData();
    formData.append('category_id', categoryId);
    formData.append('amount', String(amountCents));
    if (eventId === NO_EVENT) {
        formData.append('spent_on', spentOn);
    } else {
        formData.append('event_id', eventId);
    }
    if (data.musician.is_board && musicianId) {
        formData.append('musician_id', musicianId);
    }
    if (comment) formData.append('comment', comment);
    for (const file of files) {
        formData.append('files', file);
    }
    createExpense.mutate(formData);
}
</script>

<svelte:head>
    <title>{m.expenses_newExpense()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.expenses_newExpense()} {backHref} />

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

        {#if data.musician.is_board}
            <ClaimantField
                slug={page.params.slug as string}
                selfId={data.musician.id}
                value={musicianId}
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
                                aria-label="Remove"
                            >
                                <X size={14} />
                            </button>
                        </div>
                    {/each}
                </div>
            {/if}

            {#if files.length < 10}
                <FileDropzone
                    accept="image/jpeg,image/png,image/webp,image/gif,application/pdf"
                    maxFiles={10 - files.length}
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
                disabled={createExpense.isPending || leaving}
            >
                {createExpense.isPending || leaving ? m.expenses_creating() : m.expenses_createExpense()}
            </button>
        </div>
    </form>
</section>
