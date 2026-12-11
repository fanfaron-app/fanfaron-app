<script lang="ts" module>
import type { ExpenseCategoryRef } from '#lib/expenses.ts';

export interface ExpenseItem {
    id: string;
    category: ExpenseCategoryRef | null;
    comment: string | null;
    amount: number;
    status: string;
    reimbursed_amount: number | null;
    /** What the board said to the musician when it settled the claim.
     *  Absent from a copy cached before the API sent it. */
    board_note?: string | null;
    /** None for a purchase outside any event. */
    event_id: string | null;
    event_name: string | null;
    event_type?: string | null;
    event_start_date: string | null;
    event_all_day: boolean;
    /** The day of a purchase outside any event. */
    spent_on?: string | null;
    musician_id: string;
    musician_name: string;
    musician_avatar: string | null;
    attachments: { id: string }[];
    created_at: string;
    fanfare_name?: string;
    fanfare_slug?: string;
    fanfare_logo?: string | null;
}
</script>

<script lang="ts">
import { ReceiptEuro } from '@lucide/svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import ExpenseTitle from '#lib/components/ExpenseTitle.svelte';
import { tick } from 'svelte';
import { page } from '$app/state';
import Avatar from '#lib/components/Avatar.svelte';
import InfiniteList from '#lib/components/InfiniteList.svelte';
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import {
    claimEventLabel,
    expenseStatusLabel,
    expenseStatusText,
} from '#lib/expenses.ts';
import { formatAmount } from '#lib/format.ts';
import { expenseListFilters, expenseListSource } from '#lib/list-sources.ts';
import * as m from '#lib/paraglide/messages.js';
import { morphToDetail } from '#lib/view-transition.ts';

interface Props {
    fanfareSlug: string;
    isBoard?: boolean;
    compact?: boolean;
    currentExpenseId?: string;
    /** Aggregated "all bands" mode: fetch /api/auth/expenses (no filters), show
     *  the submitter and a fanfare pastille, linking each item to its band. */
    aggregated?: boolean;
}

const {
    fanfareSlug,
    isBoard = false,
    compact = false,
    currentExpenseId,
    aggregated = false,
}: Props = $props();

// The filters live in the address, which a claim beside the list carries too.
const filters = $derived(expenseListFilters(page.url));
const effectiveStatus = $derived(filters.status);

// Claim links carry the filters, so the list beside a claim stays the same.
// The aggregated list filters on the status only.
const listParams = $derived.by(() => {
    const params = new URLSearchParams();
    if (effectiveStatus) params.set('status', effectiveStatus);
    if (!aggregated) {
        if (filters.eventId) params.set('event_id', filters.eventId);
        if (filters.musicianId) params.set('musician_id', filters.musicianId);
    }
    return params;
});

/** The address of a claim of the list. */
function claimHref(e: ExpenseItem): string {
    const params = new URLSearchParams(listParams);
    if (aggregated) params.set('f', e.fanfare_slug ?? '');
    const qs = params.toString();
    const base = `/fanfare/${aggregated ? 'all' : fanfareSlug}/expenses/${e.id}`;
    return qs ? `${base}?${qs}` : base;
}

// A filter change or band switch is a new query key (cold, skeleton); an
// expense mutation invalidating ['expenses'] refetches in place (warm).
const scope = $derived(aggregated ? 'all' : fanfareSlug);
const source = $derived(expenseListSource<ExpenseItem>(scope, filters));

async function scrollToCurrent() {
    if (!compact || !currentExpenseId) return;
    await tick();
    document
        .getElementById(`expense-list-${currentExpenseId}`)
        ?.scrollIntoView({ block: 'center' });
}
</script>

<InfiniteList queryKey={source.queryKey} queryFn={source.queryFn} onLoaded={scrollToCurrent}>
	{#snippet list(expenses)}
		<ul class={compact ? 'space-y-0.5' : 'space-y-1.5'} role="list">
			{#each expenses as e (e.id)}
				<li id="expense-list-{e.id}">
					<a
						href={claimHref(e)}
						aria-current={currentExpenseId === e.id ? 'page' : undefined}
						use:morphToDetail
						class="block rounded-lg px-3 py-2.5 border-2 relative row-press transition-colors {currentExpenseId === e.id ? 'bg-primary-500/10 border-primary-500/30' : 'border-transparent hover:bg-surface-100-900'}"
					>
						{@render itemBody(e)}
					</a>
				</li>
			{/each}
		</ul>
	{/snippet}
	{#snippet empty()}
		<EmptyState icon={ReceiptEuro} message={m.expenses_noExpenses()} />
	{/snippet}
	<!-- Rows with the markup of the claims, so they are as tall: the title and
	     the event, then the amount and the status. -->
	{#snippet skeleton()}
		<SkeletonRows count={9} class={compact ? 'space-y-0.5' : 'space-y-1.5'} rowClass="block rounded-lg px-3 py-2.5 border-2 border-transparent">
			{#snippet row()}
				<div class="flex items-center gap-3 min-w-0">
					<div class="min-w-0 flex-1">
						<span class="block text-sm"><TextBar length={14} /></span>
						<div class="flex items-center gap-1.5 mt-0.5 min-w-0">
							{#if isBoard || aggregated}
								<span class="w-5 h-5 shrink-0 rounded-full bg-surface-200-800"></span>
							{/if}
							<span class="text-xs"><TextBar length={12} /></span>
						</div>
					</div>
					<div class="text-right shrink-0">
						<span class="block text-sm font-medium"><TextBar length={6} /></span>
						<span class="text-xs"><TextBar length={8} /></span>
					</div>
				</div>
			{/snippet}
		</SkeletonRows>
	{/snippet}
</InfiniteList>

{#snippet itemBody(e: ExpenseItem)}
	<div class="flex items-center gap-3 min-w-0">
		<div class="min-w-0 flex-1">
			<span class="text-sm flex min-w-0">
				<ExpenseTitle claim={e} />{#if aggregated}<span class="text-surface-400 shrink-0">{` · ${e.fanfare_name}`}</span>{/if}
			</span>
			<div class="flex items-center gap-1.5 mt-0.5 min-w-0">
				{#if isBoard || aggregated}
					<Avatar avatar={e.musician_avatar} name={e.musician_name} size="xs" />
					<span class="text-xs text-surface-400 truncate">{e.musician_name}</span>
					<span class="text-xs text-surface-400">&middot;</span>
				{/if}
				<span class="text-xs text-surface-400 truncate">
					{claimEventLabel(e)}
				</span>
			</div>
		</div>
		<!-- One amount: what was reimbursed once decided, else what was spent.
		     The status under it says which. -->
		<div class="text-right shrink-0">
			<span class="block text-sm font-medium tabular-nums">
				{formatAmount(e.status === 'REIMBURSED' && e.reimbursed_amount != null ? e.reimbursed_amount : e.amount)}
			</span>
			<span class="text-xs {expenseStatusText(e.status)}">{expenseStatusLabel(e.status)}</span>
		</div>
	</div>
{/snippet}
