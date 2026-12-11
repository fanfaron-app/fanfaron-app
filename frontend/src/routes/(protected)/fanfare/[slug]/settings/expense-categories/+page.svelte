<script lang="ts">
import { ChevronRight, Plus, Tags } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import EmptyState from '#lib/components/EmptyState.svelte';
import Fab from '#lib/components/Fab.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import { featureAvailable } from '#lib/features.ts';
import { formatPercent } from '#lib/format.ts';
import { writeGuard } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { expenseCategoriesOptions } from '#lib/queries/expense-categories.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let { data } = $props();

// Categories only exist while the band has expenses on.
$effect(() => {
    if (!featureAvailable(data.fanfare, 'expenses'))
        goto(`/fanfare/${page.params.slug}/settings`);
});

// Every member files claims under these, so every member may read them; only
// the board changes them.
const categoriesQuery = createQuery(() =>
    expenseCategoriesOptions(page.params.slug as string),
);
const categories = $derived(categoriesQuery.data ?? []);
const base = $derived(
    `/fanfare/${page.params.slug}/settings/expense-categories`,
);

const pageActions = $derived(
    data.musician.is_board
        ? [
              {
                  icon: Plus,
                  label: m.expenseCategories_add(),
                  href: `${base}/new`,
              },
          ]
        : [],
);
</script>

<svelte:head>
	<title>{m.settings_expenseCategories()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader
	title={m.settings_expenseCategories()}
	actions={pageActions}
	backHref={`/fanfare/${page.params.slug}/settings`}
/>

<section class="space-y-4">
	<p class="text-sm text-surface-700-300">{m.expenseCategories_intro()}</p>

	{#if categoriesQuery.isPending}
		<SkeletonList count={3} lines={1} />
	{:else if categoriesQuery.isError}
		<LoadFailure retry={() => categoriesQuery.refetch()} compact />
	{:else if categories.length === 0}
		<EmptyState icon={Tags} message={m.expenseCategories_empty()} />
	{:else}
		<ul class="divide-y divide-surface-200-800">
			{#each categories as category (category.id)}
				<li>
					{#snippet row()}
						<span class="flex-1 min-w-0 truncate">{category.name}</span>
						<!-- Only a share below 100 % gets the badge's colour; both get its
						     padding, so the shares line up. -->
						<span
							class={category.rate === 100
								? 'badge text-sm font-normal text-surface-700-300'
								: 'badge preset-tonal-primary text-sm font-semibold'}
						>
							{formatPercent(category.rate)}
						</span>
					{/snippet}
					{#if data.musician.is_board}
						<a
							use:writeGuard
							href="{base}/{category.id}/edit"
							class="relative -mx-3 flex items-center gap-3 rounded-lg px-3 py-3 min-h-12 row-press hover:bg-surface-100-900 transition-colors"
						>
							{@render row()}
							<ChevronRight size={18} class="text-surface-500 shrink-0" aria-hidden="true" />
						</a>
					{:else}
						<div class="flex items-center gap-3 py-3 min-h-12">
							{@render row()}
						</div>
					{/if}
				</li>
			{/each}
		</ul>
	{/if}

	<p class="text-sm text-surface-600-400">{m.expenseCategories_noCategoryNote()}</p>
</section>

{#if data.musician.is_board}
	<Fab href="{base}/new" label={m.expenseCategories_add()} />
{/if}
