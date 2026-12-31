<script lang="ts" module>
import { NO_EVENT } from '#lib/expenses.ts';
import { ALL_SCOPE } from '#lib/nav.ts';

/** Where back leads from a claim. The board goes back to the musician's or
 *  the event's claims it opened the claim from (?view), not the bare
 *  directory, which would show nothing selected. A member has no tabs and
 *  goes back to their list, with its filters kept. The claim says whose it
 *  is; the address says it while the claim loads. */
export function claimBackHref(
    url: { searchParams: { get(name: string): string | null }; search: string },
    scope: string,
    fanfareSlug: string,
    claim?: { musician_id: string; event_id: string | null },
): string {
    const view = url.searchParams.get('view');
    // The aggregated scope addresses a drill-down by its band, as its
    // directory does.
    const band = scope === ALL_SCOPE ? `?f=${fanfareSlug}` : '';
    const base = `/fanfare/${scope}/expenses`;
    if (view === 'musician') {
        const id = claim?.musician_id ?? url.searchParams.get('musician_id');
        return id ? `${base}/by-musician/${id}${band}` : `${base}/by-musician`;
    }
    if (view === 'event') {
        const id = claim
            ? (claim.event_id ?? NO_EVENT)
            : url.searchParams.get('event_id');
        return id ? `${base}/by-event/${id}${band}` : `${base}/by-event`;
    }
    return `${base}${scope === ALL_SCOPE ? '' : url.search}`;
}
</script>

<script lang="ts">
import {
    CalendarDays,
    Check,
    FileText,
    LoaderCircle,
    Pencil,
} from '@lucide/svelte';
import { createMutation } from '@tanstack/svelte-query';
import { apiUrl } from '#lib/api.ts';
import Fab from '#lib/components/Fab.svelte';
import Markdown from '#lib/components/Markdown.svelte';
import MemberZone from '#lib/components/MemberZone.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import ReimburseAmount from '#lib/components/ReimburseAmount.svelte';
import ReimburseFigures from '#lib/components/ReimburseFigures.svelte';
import RichTextArea from '#lib/components/RichTextArea.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import type { ExpenseDetail } from '#lib/expenses.ts';
import {
    claimEventLabel,
    expenseStatusBadge,
    expenseStatusLabel,
    expenseTitle,
} from '#lib/expenses.ts';
import {
    formatAmount,
    formatDateTime,
    formatDay,
    formatPercent,
} from '#lib/format.ts';
import { reimburseOptions } from '#lib/mutations/expenses.ts';
import { writesBlocked } from '#lib/offline/guard.ts';
import { FailedImages } from '#lib/offline/failed-images.ts';
import { offlineImage } from '#lib/offline/image.ts';
import * as m from '#lib/paraglide/messages.js';
import { shareForAmount, startingAmount } from '#lib/reimburse.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

/** What this component reads, rather than one route's whole data: it renders
 *  from its own route and from the activity feed's polymorphic detail route,
 *  whose loads return different shapes sharing what is needed here. */
interface Props {
    data: {
        fanfare: { slug: string; name: string };
        musician: { id: string; is_board: boolean };
        expense: ExpenseDetail;
    };
    preview?: boolean;
    /** A swipe has committed to this preview: declare the header now, so the
     *  chrome names the panel sliding in rather than the one leaving. */
    committed?: boolean;
    backHref?: string;
}

let {
    data,
    preview = false,
    committed = false,
    backHref: backHrefOverride,
}: Props = $props();
const failedImages = new FailedImages();

const fanfareSlug = $derived(data.fanfare.slug);
// Scope slug ('all' in the aggregated view, the band slug in mono): drives the
// back/return navigation so it stays in the scope the detail was opened from.
const scopeSlug = $derived(page.params.slug);
// Opened from the activity feed, the override wins so back returns to it.
const backHref = $derived(
    backHrefOverride ??
        claimBackHref(page.url, scopeSlug ?? '', fanfareSlug, data.expense),
);

const expense = $derived(data.expense);

// The expense does not carry the contact details: the card reads them off the
// member list, already filtered for this reader.
const claimant = $derived({
    musicianId: expense.musician_id,
    name: expense.musician_name,
    avatar: expense.musician_avatar,
});

// The amount the board set, kept with the claim and the amount it was set for:
// a refresh keeps it, but another claim, or a claim whose amount was edited
// meanwhile, starts again from its own default.
let adjusted = $state<{ id: string; spent: number; cents: number } | null>(
    null,
);
const reimburseCents = $derived(
    adjusted?.id === expense.id && adjusted.spent === expense.amount
        ? adjusted.cents
        : startingAmount(expense),
);
const noteId = $props.id();
// What the board says to the musician when it settles the claim. Another
// claim, reached by a swipe, starts with none.
let note = $state('');
let noteClaim = '';
$effect.pre(() => {
    if (expense.id === noteClaim) return;
    noteClaim = expense.id;
    note = '';
});
let processError = $state('');

const isOwner = $derived(expense.musician_id === data.musician.id);
const isBoard = $derived(data.musician.is_board);
const isPending = $derived(expense.status === 'PENDING');
// Board may edit/delete any claim; an owner only their own while pending. The
// same predicate gates deletion, which lives in the edit page: reading and
// destroying are different intents.
const canEdit = $derived(isBoard || (isOwner && isPending));
const canProcess = $derived(isBoard && isPending);

// The event shows under the title, and a button of the header leads to it:
// a clickable subtitle is not a pattern the app uses.
const detailActions: HeaderAction[] = $derived([
    ...(expense.event_id
        ? [
              {
                  icon: CalendarDays,
                  label: m.expenses_seeEvent(),
                  href: `/fanfare/${fanfareSlug}/events/${expense.event_id}`,
                  primary: true,
                  offlineSafe: true,
              },
          ]
        : []),
    ...(canEdit
        ? [
              {
                  icon: Pencil,
                  label: m.common_edit(),
                  href: `/fanfare/${fanfareSlug}/expenses/${expense.id}/edit`,
              },
          ]
        : []),
]);

const reimburse = createMutation(() => ({
    ...reimburseOptions(fanfareSlug, () => goto(backHref)),
    onError: (err: Error) => {
        processError = writeErrorMessage(err, m.expenses_failedToReimburse);
    },
}));
const processing = $derived(reimburse.isPending);

/** Settle the claim at the amount set, nothing included, with the note. */
function settleExpense() {
    if (writesBlocked()) return;
    processError = '';
    reimburse.mutate([
        {
            id: expense.id,
            reimbursed_amount: reimburseCents,
            note: note.trim() || undefined,
        },
    ]);
}

const decidedOn = $derived(
    expense.decided_at
        ? m.expenses_decidedOn({ date: formatDay(expense.decided_at) })
        : '',
);

// The line under the reimbursed amount: the category's share while the board
// decides; once reimbursed, the share it got and the day. The amount itself
// stands alone, so it lines up with the spent one.
const amountHint = $derived.by(() => {
    if (canProcess && expense.category) {
        return m.expenses_categoryShare({
            name: expense.category.name,
            rate: formatPercent(expense.category.rate),
        });
    }
    const share =
        expense.status === 'REIMBURSED' && expense.reimbursed_amount != null
            ? formatPercent(
                  shareForAmount(expense.amount, expense.reimbursed_amount),
                  { decimals: 1 },
              )
            : '';
    return [share, decidedOn].filter(Boolean).join(' · ');
});
// One amount of the card: a row when the card is narrow, a tile when wide.
const TILE =
    'flex items-center justify-between gap-3 @min-[35rem]:flex-1 @min-[35rem]:min-w-0 @min-[35rem]:flex-col @min-[35rem]:items-start @min-[35rem]:justify-start @min-[35rem]:gap-1.5';
// The status shows once, in the second amount: its label says what it holds.
const reimbursedLabel = $derived(
    canProcess
        ? m.expenses_toReimburse()
        : expense.status === 'REIMBURSED'
          ? m.expenses_reimbursedAmount()
          : m.expenses_reimbursement(),
);
</script>

<svelte:head>
    {#if !preview}
        <title>{expenseTitle(expense)} - {data.fanfare.name} - Fanfaron.app</title>
    {/if}
</svelte:head>

{#if !preview || committed}
	<PageHeader
		title={expenseTitle(expense)}
		subtitle={claimEventLabel(expense) || null}
		actions={detailActions}
		backHref={backHref}
	/>
{/if}

<section class="space-y-6">
    <div class="space-y-4">
        <!-- The negative margin keeps the 48px area from pushing the rest down. -->
        <div class="flex">
            <MemberZone slug={fanfareSlug} person={claimant} class="-my-1">
                {#snippet children(name)}
                    <div>
                        <p class="font-medium">{@render name()}</p>
                        <p class="text-xs text-surface-500">{formatDateTime(expense.created_at)}</p>
                    </div>
                {/snippet}
            </MemberZone>
        </div>

        {#if expense.comment}
            <div>
                <p class="text-sm text-surface-500 mb-1">{m.expenses_comment()}</p>
                <Markdown content={expense.comment} class="text-sm" />
            </div>
        {/if}

        <!-- What was spent and what is reimbursed, with the decision when the
             board has one to make. On a narrow card, each label is left of its
             value. On a wide card, the two amounts are tiles with the label
             above the value, so a label stays next to its value. -->
        <div class="card preset-outlined-surface-200-800 p-4 space-y-3 @container">
            <div class="flex flex-col gap-3 @min-[35rem]:flex-row @min-[35rem]:gap-6">
                <div class={TILE}>
                    <span class="text-sm text-surface-600-400">{m.expenses_spent()}</span>
                    <span class="font-semibold text-lg tabular-nums {canProcess ? '' : '@min-[35rem]:text-2xl'}">{formatAmount(expense.amount)}</span>
                </div>
                <div aria-hidden="true" class="hidden w-px self-stretch bg-surface-200-800 @min-[35rem]:block"></div>
                <div class={TILE}>
                    <span class="text-sm text-surface-600-400">{reimbursedLabel}</span>
                    {#if canProcess}
                        <ReimburseAmount
                            name={reimbursedLabel}
                            class="w-auto"
                            claim={expense}
                            value={reimburseCents}
                            disabled={processing}
                            onchange={(cents) => { adjusted = { id: expense.id, spent: expense.amount, cents }; }}
                        />
                    {:else if expense.status === 'REIMBURSED' && expense.reimbursed_amount != null}
                        <ReimburseFigures spent={expense.amount} cents={expense.reimbursed_amount} share={false} class="text-lg @min-[35rem]:text-2xl" />
                    {:else}
                        <span class="badge {expenseStatusBadge(expense.status)} text-xs">
                            {expenseStatusLabel(expense.status)}
                        </span>
                    {/if}
                    {#if amountHint}
                        <p class="hidden text-xs text-surface-500 @min-[35rem]:block">{amountHint}</p>
                    {/if}
                </div>
            </div>
            {#if amountHint}
                <p class="text-xs text-surface-500 text-right @min-[35rem]:hidden">{amountHint}</p>
            {/if}

            {#if expense.board_note}
                <div class="rounded-container bg-surface-100-900 p-3 space-y-0.5">
                    <p class="text-xs font-semibold text-surface-600-400">{m.expenses_boardNote()}</p>
                    <Markdown content={expense.board_note} class="text-sm" />
                </div>
            {/if}

            {#if canProcess}
                <div class="border-t border-surface-200-800 pt-3 space-y-1">
                    <label for={noteId} class="field-label">{m.expenses_noteLabel()}</label>
                    <RichTextArea
                        id={noteId}
                        cite={false}
                        bind:value={note}
                        disabled={processing}
                        placeholder={m.expenses_notePlaceholder()}
                        rows={2}
                        maxlength={2000}
                        class="textarea text-sm w-full"
                    />
                </div>
                {#if processError}
                    <div class="card preset-filled-error-500 p-2 text-sm" role="alert">{processError}</div>
                {/if}
                <div class="flex flex-col gap-2 @min-[35rem]:flex-row-reverse">
                    <button type="button" class="btn preset-filled-success-500" disabled={processing} onclick={settleExpense}>
                        {#if reimburse.isPending}<LoaderCircle class="animate-spin" />{:else}<Check />{/if}
                        {reimburseCents > 0 ? m.expenses_settleAmount({ amount: formatAmount(reimburseCents) }) : m.expenses_settleNothing()}
                    </button>
                </div>
            {/if}
        </div>

        {#if expense.attachments && expense.attachments.length > 0}
            <div>
                <p class="text-sm text-surface-500 mb-2">{m.expenses_attachments()}</p>
                <div class="grid grid-cols-1 gap-2 medium:grid-cols-2">
                    {#each expense.attachments as att (att.id)}
                        <a
                            href={apiUrl(att.filename)}
                            target="_blank"
                            rel="noopener noreferrer"
                            class="card preset-outlined-surface-200-800 p-3 flex items-center gap-2 hover:bg-surface-100-900 transition-colors"
                        >
                            {#if att.content_type?.startsWith('image/') && !failedImages.has(att.id)}
                                <img
                                    use:offlineImage={apiUrl(att.filename)}
                                    onerror={failedImages.onerror(att.id)}
                                    alt={att.original_name}
                                    class="w-10 h-10 rounded object-cover"
                                />
                            {:else}
                                <FileText size={20} class="text-surface-400 shrink-0" />
                            {/if}
                            <span class="text-xs truncate">{att.original_name}</span>
                        </a>
                    {/each}
                </div>
            </div>
        {/if}
    </div>
</section>

{#if !preview && canEdit}
    <Fab href="/fanfare/{fanfareSlug}/expenses/{expense.id}/edit" label={m.common_edit()}>
        {#snippet icon()}
            <Pencil size={24} />
        {/snippet}
    </Fab>
{/if}

