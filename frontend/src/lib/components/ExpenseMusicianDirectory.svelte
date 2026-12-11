<script lang="ts">
import { ChevronRight, ReceiptEuro } from '@lucide/svelte';
import Avatar from '#lib/components/Avatar.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import InfiniteList from '#lib/components/InfiniteList.svelte';
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { formatAmount } from '#lib/format.ts';
import { expenseDirectorySource } from '#lib/list-sources.ts';
import * as m from '#lib/paraglide/messages.js';
import { morphToDetail } from '#lib/view-transition.ts';

interface Props {
    fanfareSlug: string;
    currentMusicianId?: string;
    /** Aggregated "all bands" mode: fetch /api/auth/expenses/by-musician and
     *  link each row to the drill-down within the "all" scope via ?f. */
    aggregated?: boolean;
}

const { fanfareSlug, currentMusicianId, aggregated = false }: Props = $props();

interface Row {
    musician_id: string;
    musician_name: string;
    musician_avatar: string | null;
    has_left: boolean;
    pending_count: number;
    pending_total: number;
    /** What the pending claims come to at their category's share. Absent from
     *  a copy cached before the API sent it. */
    pending_due?: number;
    fanfare_name?: string;
    fanfare_slug?: string;
    fanfare_logo?: string | null;
}

const scope = $derived(aggregated ? 'all' : fanfareSlug);
const source = $derived(expenseDirectorySource<Row>(scope, 'by-musician'));
</script>

<InfiniteList queryKey={source.queryKey} queryFn={source.queryFn}>
	{#snippet list(rows)}
		<ul class="space-y-0.5" role="list">
			{#each rows as r (r.musician_id)}
				<li>
					<a
						href={aggregated
							? `/fanfare/all/expenses/by-musician/${r.musician_id}?f=${r.fanfare_slug}`
							: `/fanfare/${fanfareSlug}/expenses/by-musician/${r.musician_id}`}
						aria-current={currentMusicianId === r.musician_id ? 'page' : undefined}
						use:morphToDetail
						class="flex items-center gap-3 rounded-lg px-3 py-2.5 border-2 relative row-press transition-colors {currentMusicianId === r.musician_id ? 'bg-primary-500/10 border-primary-500/30' : 'border-transparent hover:bg-surface-100-900'}"
					>
						<Avatar avatar={r.musician_avatar} name={r.musician_name} size="sm" />
						<div class="min-w-0 flex-1">
							<p class="font-medium text-sm truncate">{r.musician_name}{#if aggregated && r.fanfare_name}<span class="text-surface-400 font-normal">{` · ${r.fanfare_name}`}</span>{/if}</p>
							<!-- Somebody who left only reaches this list while they are owed
							     something, so the marker says why a stranger to the roster is
							     here rather than decorating the row. -->
							{#if r.has_left}
								<p class="text-xs text-surface-500">{m.musicians_left()}</p>
							{/if}
						</div>
						<!-- Like the event list: what the board would reimburse, as the
						     musician's page totals it, and under it what is left to do,
						     which stands out; "Up to date" stays quiet. -->
						<span class="text-right shrink-0">
							{#if r.pending_count > 0}
								<span class="block text-sm font-semibold tabular-nums">{formatAmount(r.pending_due ?? r.pending_total)}</span>
								<span class="text-xs text-warning-700-300">{m.expenses_pendingCount({ count: r.pending_count })}</span>
							{:else}
								<span class="text-xs text-surface-400">{m.expenses_upToDate()}</span>
							{/if}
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
	<!-- Rows with the markup of the musicians, so they are as tall: the photo
	     and the name, then the amount and how many claims wait. -->
	{#snippet skeleton()}
		<SkeletonRows count={9} class="space-y-0.5" rowClass="flex items-center gap-3 rounded-lg px-3 py-2.5 border-2 border-transparent">
			{#snippet row()}
				<span class="w-8 h-8 shrink-0 rounded-full bg-surface-200-800"></span>
				<div class="min-w-0 flex-1">
					<p class="font-medium text-sm"><TextBar length={12} /></p>
				</div>
				<span class="text-right shrink-0">
					<span class="block text-sm font-semibold"><TextBar length={6} /></span>
					<span class="text-xs"><TextBar length={9} /></span>
				</span>
				<span class="size-4 shrink-0"></span>
			{/snippet}
		</SkeletonRows>
	{/snippet}
</InfiniteList>
