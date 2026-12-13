<script lang="ts">
import { ChevronRight, ReceiptEuro } from '@lucide/svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import InfiniteList from '#lib/components/InfiniteList.svelte';
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { eventRefLabel } from '#lib/eventTypes.ts';
import { NO_EVENT } from '#lib/expenses.ts';
import { formatAmount, formatDay } from '#lib/format.ts';
import { expenseDirectorySource } from '#lib/list-sources.ts';
import * as m from '#lib/paraglide/messages.js';
import { morphToDetail } from '#lib/view-transition.ts';
import { page } from '$app/state';

interface Props {
    fanfareSlug: string;
    currentEventId?: string;
    /** Aggregated "all bands" mode: fetch /api/auth/expenses/by-event and link
     *  each row to the drill-down within the "all" scope via ?f. */
    aggregated?: boolean;
}

const { fanfareSlug, currentEventId, aggregated = false }: Props = $props();

interface Row {
    /** None on the row that gathers the claims with no event. */
    event_id: string | null;
    event_name: string | null;
    event_group_name?: string | null;
    event_type?: string | null;
    event_start_date: string | null;
    event_all_day: boolean;
    claim_count: number;
    pending_count: number;
    person_count: number;
    total_cost: number;
    /** What the pending claims come to at their category's share. Absent, like
     *  the next one, from a copy cached before the API sent it. */
    pending_due?: number;
    /** What the band paid back on the reimbursed claims. */
    reimbursed_total?: number;
    fanfare_name?: string;
    fanfare_slug?: string;
    fanfare_logo?: string | null;
}

const scope = $derived(aggregated ? 'all' : fanfareSlug);

/** What the address of a row says in place of an event id. */
function rowId(r: Row): string {
    return r.event_id ?? NO_EVENT;
}

/** Whether a row is the one open beside the list. Across all bands, each band
 *  has its own "No event" row, told apart by the band in the address. */
function isCurrent(r: Row): boolean {
    if (currentEventId !== rowId(r)) return false;
    return (
        !aggregated ||
        r.event_id !== null ||
        page.url.searchParams.get('f') === r.fanfare_slug
    );
}
const source = $derived(expenseDirectorySource<Row>(scope, 'by-event'));
</script>

<InfiniteList queryKey={source.queryKey} queryFn={source.queryFn}>
	{#snippet list(rows)}
		<ul class="space-y-0.5" role="list">
			{#each rows as r (`${rowId(r)}:${r.fanfare_slug ?? ''}`)}
				<li>
					<a
						href={aggregated
							? `/fanfare/all/expenses/by-event/${rowId(r)}?f=${r.fanfare_slug}`
							: `/fanfare/${fanfareSlug}/expenses/by-event/${rowId(r)}`}
						aria-current={isCurrent(r) ? 'page' : undefined}
						use:morphToDetail
						class="flex items-center gap-3 rounded-lg px-3 py-2.5 border-2 relative row-press transition-colors {isCurrent(r) ? 'bg-primary-500/10 border-primary-500/30' : 'border-transparent hover:bg-surface-100-900'}"
					>
						<div class="min-w-0 flex-1">
							<p class="font-medium text-sm truncate">{r.event_id ? eventRefLabel(r) : m.expenses_noEvent()}{#if aggregated && r.fanfare_name}<span class="text-surface-400 font-normal">{` · ${r.fanfare_name}`}</span>{/if}</p>
							<!-- The date stays: events repeat their name. -->
							{#if r.event_start_date}
								<p class="text-xs text-surface-400 truncate">{formatDay(r.event_start_date, r.event_all_day)}</p>
							{/if}
						</div>
						<!-- What is left to reimburse while claims wait, what was
						     reimbursed once all are settled; the progress under it says
						     which, and stands out while something is left to do. -->
						<span class="text-right shrink-0">
							<span class="block text-sm font-semibold tabular-nums">
								{formatAmount(r.pending_count > 0 ? (r.pending_due ?? r.total_cost) : (r.reimbursed_total ?? r.total_cost))}
							</span>
							<span class="text-xs {r.pending_count > 0 ? 'text-warning-700-300' : 'text-surface-400'}">
								{m.expenses_processedCount({ processed: r.claim_count - r.pending_count, total: r.claim_count })}
							</span>
						</span>
						<ChevronRight size={16} class="text-surface-400 shrink-0" />
					</a>
				</li>
			{/each}
		</ul>
	{/snippet}
	{#snippet empty()}
		<EmptyState icon={ReceiptEuro} message={m.expenses_noExpenses()} />
	{/snippet}
	<!-- Rows with the markup of the events, so they are as tall: the name and
	     the date, then the amount and how many claims are processed. -->
	{#snippet skeleton()}
		<SkeletonRows count={9} class="space-y-0.5" rowClass="flex items-center gap-3 rounded-lg px-3 py-2.5 border-2 border-transparent">
			{#snippet row()}
				<div class="min-w-0 flex-1">
					<p class="font-medium text-sm"><TextBar length={14} /></p>
					<p class="text-xs"><TextBar length={10} /></p>
				</div>
				<span class="text-right shrink-0">
					<span class="block text-sm font-semibold"><TextBar length={6} /></span>
					<span class="text-xs"><TextBar length={8} /></span>
				</span>
				<span class="size-4 shrink-0"></span>
			{/snippet}
		</SkeletonRows>
	{/snippet}
</InfiniteList>
