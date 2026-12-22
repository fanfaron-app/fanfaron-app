<script lang="ts">
import type { QueryKey } from '@tanstack/svelte-query';
import type { ComponentProps } from 'svelte';
import DetailGate from '#lib/components/DetailGate.svelte';
import type { ExpenseItem } from '#lib/components/ExpenseList.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { createDetailQuery } from '#lib/detail-query.svelte.ts';
import { claimEventLabel, expenseTitle } from '#lib/expenses.ts';
import { findListItem } from '#lib/list-query.ts';
import { family } from '#lib/query.ts';
import { page } from '$app/state';
import ExpenseDetail, { claimBackHref } from './ExpenseDetail.svelte';
import ExpenseDetailSkeleton from './ExpenseDetailSkeleton.svelte';

type DetailData = ComponentProps<typeof ExpenseDetail>['data'];

interface Props {
    /** The band context of the layout, and the claim the load started. */
    data: Pick<DetailData, 'fanfare' | 'musician'> & {
        queryKey: QueryKey;
        path: string;
        expenseId: string;
    };
    /** A swipe preview, beside the page being read. */
    preview?: boolean;
    /** A swipe has committed to this preview: declare the header now, so the
     *  chrome names the panel sliding in rather than the one leaving. */
    committed?: boolean;
    backHref?: string;
}

let { data, preview = false, committed = false, backHref }: Props = $props();

// What the list row knew, shown while the rest loads: a member's list, or
// the musician's or the event's claims the board opened it from.
const seed = $derived(
    findListItem<ExpenseItem>(family('expenses'), data.expenseId),
);

const back = $derived(
    backHref ??
        claimBackHref(
            page.url,
            page.params.slug ?? '',
            data.fanfare.slug,
            seed,
        ),
);

// Leaves when the claim is gone.
const query = createDetailQuery<DetailData['expense']>(
    () => ({ queryKey: data.queryKey, path: data.path }),
    () => ({ href: back, enabled: !preview }),
);
</script>

<DetailGate {query} {preview}>
	{#snippet content(expense)}
		<ExpenseDetail data={{ fanfare: data.fanfare, musician: data.musician, expense }} {preview} {committed} {backHref} />
	{/snippet}
	{#snippet skeleton()}
		{#if !preview || committed}
			<PageHeader
				title={seed ? expenseTitle(seed) : ''}
				subtitle={seed ? claimEventLabel(seed) || null : null}
				backHref={back}
			/>
		{/if}
		<ExpenseDetailSkeleton {seed} />
	{/snippet}
</DetailGate>
