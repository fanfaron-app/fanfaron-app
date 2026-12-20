<script lang="ts">
import {
    ArrowRight,
    Check,
    LoaderCircle,
    Paperclip,
    Plus,
    ReceiptEuro,
} from '@lucide/svelte';
import { createMutation } from '@tanstack/svelte-query';
import {
    CLAIM_ARROW,
    CLAIM_CARD,
    CLAIM_GRID,
    CLAIM_PLAIN,
    CLAIM_ROW,
    CLAIM_SECTION,
    CLAIM_SPENT,
    CLAIM_TITLE,
} from '#lib/claim-grid.ts';
import ClaimHeader from '#lib/components/ClaimHeader.svelte';
import ClaimTable from '#lib/components/ClaimTable.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import type { ExpenseItem } from '#lib/components/ExpenseList.svelte';
import ExpenseTitle from '#lib/components/ExpenseTitle.svelte';
import Fab from '#lib/components/Fab.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import ReimburseAmount from '#lib/components/ReimburseAmount.svelte';
import ReimburseFigures from '#lib/components/ReimburseFigures.svelte';
import RichTextArea from '#lib/components/RichTextArea.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import {
    claimEventLabel,
    DRILL_DOWN_STATUSES,
    expenseTitle,
} from '#lib/expenses.ts';
import { formatAmount } from '#lib/format.ts';
import { plainText } from '#lib/markdown.ts';
import { reimburseOptions } from '#lib/mutations/expenses.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { startingAmount } from '#lib/reimburse.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

interface Props {
    data: {
        fanfare: { slug: string };
        musician: { is_board: boolean };
        claims: ExpenseItem[];
        musicianId: string;
        musicianName: string;
    };
    preview?: boolean;
}

let { data, preview = false }: Props = $props();

// fanfareSlug is the real band (from ?f in "all" scope) — used for the
// settling API call. scopeSlug is what navigation stays within.
const fanfareSlug = $derived(data.fanfare.slug);
const isBoard = $derived(data.musician.is_board);
const isAll = $derived(page.params.slug === ALL_SCOPE);
const scopeSlug = $derived(page.params.slug);
const backHref = $derived(`/fanfare/${scopeSlug}/expenses/by-musician`);
/** A claim of this list. Its address names the musician, so the swipe from
 *  it goes through this list, in the order shown here. */
function claimHref(id: string): string {
    const params = new URLSearchParams();
    if (isAll) params.set('f', fanfareSlug);
    params.set('view', 'musician');
    params.set('musician_id', page.params.musicianId ?? '');
    params.set('status', DRILL_DOWN_STATUSES);
    return `/fanfare/${isAll ? 'all' : fanfareSlug}/expenses/${id}?${params}`;
}

// Add an expense on this musician's behalf (board). The new-expense form lives
// in the concrete band (not the "all" scope), with the musician pre-selected;
// view=musician keeps the master on the By-musician tab with this row selected.
const newExpenseHref = $derived(
    `/fanfare/${fanfareSlug}/expenses/new?musician=${page.params.musicianId}&view=musician`,
);
const headerActions: HeaderAction[] = $derived(
    isBoard
        ? [{ icon: Plus, label: m.expenses_newExpense(), href: newExpenseHref }]
        : [],
);

const noteId = $props.id();
// What the board says to the musician, sent with each claim it settles.
let note = $state('');
let error = $state('');

const claims = $derived(data.claims);
/** The amounts the board changed, by claim, with what the claim said was
 *  spent at the time. The others start from the claim's own. */
let amounts: Map<string, { spent: number; cents: number }> = $state(new Map());
// A fresh load of the same musician, as when the network comes back, keeps
// what the board typed. Only another musician starts over.
let shownMusician = '';
$effect.pre(() => {
    if (data.musicianId === shownMusician) return;
    shownMusician = data.musicianId;
    note = '';
    error = '';
    amounts = new Map();
});

const pending = $derived(claims.filter((c) => c.status === 'PENDING'));
const history = $derived(claims.filter((c) => c.status !== 'PENDING'));
const musicianName = $derived(data.musicianName);
const requested = $derived(pending.reduce((sum, c) => sum + c.amount, 0));
/** The amount to reimburse on a pending claim, as set so far. */
function amountFor(claim: ExpenseItem): number {
    const set = amounts.get(claim.id);
    // A claim whose amount changed since starts over: what was set may now
    // be more than was spent.
    if (set?.spent !== claim.amount) return startingAmount(claim);
    return set.cents;
}
const total = $derived(pending.reduce((sum, c) => sum + amountFor(c), 0));

/** What a claim's amount field is called by screen readers: which claim it
 *  belongs to, since the column headers are not read. */
function fieldName(claim: ExpenseItem): string {
    const details = claim.comment ? plainText(claim.comment) : '';
    return [m.expenses_reimbursedAmount(), expenseTitle(claim), details]
        .filter(Boolean)
        .join(' · ');
}

/** Set the amount to reimburse on a claim. */
function setAmount(claim: ExpenseItem, cents: number) {
    amounts.set(claim.id, { spent: claim.amount, cents });
    amounts = new Map(amounts);
}

const reimburse = createMutation(() => ({
    ...reimburseOptions(fanfareSlug, () => goto(backHref)),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.expenses_failedToReimburse);
    },
}));
const processing = $derived(reimburse.isPending);

/** Settle every pending claim at the amount set, nothing included, each with
 *  the note. */
function settleAll() {
    if (writesBlocked()) return;
    if (pending.length === 0) return;
    error = '';
    const text = note.trim() || undefined;
    reimburse.mutate(
        pending.map((c) => ({
            id: c.id,
            reimbursed_amount: amountFor(c),
            note: text,
        })),
    );
}
</script>

<svelte:head>
	{#if !preview}
		<title>{musicianName} - {m.expenses_heading()} - Fanfaron</title>
	{/if}
</svelte:head>

{#if !preview}
	<PageHeader title={musicianName} actions={headerActions} backHref={backHref} />
{/if}

<section class="@container">
	<!-- The pending claims on the page's claim grid: their rows and total are
	     subgrids of it, so their columns line up. -->
	<div class="{CLAIM_GRID} gap-y-2">
		{#if pending.length > 0}
			<p class={CLAIM_SECTION}>{m.expenses_pendingSection()}</p>
			{#if isBoard}
				<div class="{CLAIM_CARD} gap-y-3">
					<ClaimHeader />
					{#each pending as c, i (c.id)}
						<div class="{CLAIM_ROW} gap-y-1.5 {i > 0 ? 'border-t border-surface-200-800 pt-3' : ''}">
							<a href={claimHref(c.id)} class="{CLAIM_TITLE} hover:opacity-70 transition-opacity">
								<span class="flex items-center gap-1 min-w-0">
									<ExpenseTitle claim={c} class="text-sm" />
									{#if c.attachments.length > 0}
										<Paperclip size={13} class="text-surface-400 shrink-0" />
									{/if}
								</span>
								<span class="block text-xs text-surface-400 truncate">{claimEventLabel(c)}</span>
							</a>
							<p class={CLAIM_SPENT}>
								<span class="sr-only">{m.expenses_spent()}</span>
								{formatAmount(c.amount)}
							</p>
							<ArrowRight aria-hidden="true" size={14} class={CLAIM_ARROW} />
							<ReimburseAmount
								name={fieldName(c)}
								compact
								claim={c}
								value={amountFor(c)}
								disabled={processing}
								onchange={(cents) => setAmount(c, cents)}
							/>
						</div>
					{/each}

					<!-- With one claim, a total would only repeat it. -->
					{#if pending.length > 1}
						<div class="{CLAIM_ROW} gap-y-1.5 border-t border-surface-300-700 pt-3">
							<span class="{CLAIM_TITLE} font-semibold">{m.expenses_total()}</span>
							<p class={CLAIM_SPENT}>
								<span class="sr-only">{m.expenses_spent()}</span>
								{formatAmount(requested)}
							</p>
							<ArrowRight aria-hidden="true" size={14} class={CLAIM_ARROW} />
							<!-- Padded like the fields above, so the totals sit under their amounts. -->
							<p class={CLAIM_PLAIN}>
								<ReimburseFigures spent={requested} cents={total} compact class="text-lg" />
							</p>
						</div>
					{/if}

					<div class="col-span-full space-y-1">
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
					{#if error}
						<div class="col-span-full card preset-filled-error-500 p-2 text-sm" role="alert">{error}</div>
					{/if}
					<div class="col-span-full flex flex-col-reverse gap-2 medium:flex-row medium:justify-end">
						<button type="button" class="btn preset-filled-success-500" disabled={processing} onclick={settleAll}>
							{#if reimburse.isPending}<LoaderCircle class="animate-spin" />{:else}<Check />{/if}
							{total > 0 ? m.expenses_settleAmount({ amount: formatAmount(total) }) : m.expenses_settleNothing()}
						</button>
					</div>
				</div>
			{:else}
				<ClaimTable claims={pending} href={(c) => claimHref(c.id)} context={claimEventLabel} />
			{/if}
		{/if}

		{#if pending.length === 0 && history.length === 0}
			<div class=col-span-full>
				<EmptyState icon={ReceiptEuro} message={m.expenses_noExpenses()} />
			</div>
		{/if}
	</div>

	<!-- The history has columns of its own: no field widens them, so they
	     close up to the right. -->
	{#if history.length > 0}
		<div class="space-y-2 {pending.length > 0 ? 'mt-6' : ''}">
			<p class={CLAIM_SECTION}>{m.expenses_history()}</p>
			<ClaimTable claims={history} href={(c) => claimHref(c.id)} context={claimEventLabel} share={false} standalone />
		</div>
	{/if}
</section>

{#if isBoard && !preview}
	<Fab href={newExpenseHref} label={m.expenses_newExpense()} />
{/if}
