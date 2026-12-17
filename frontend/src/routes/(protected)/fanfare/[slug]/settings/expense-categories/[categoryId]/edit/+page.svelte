<script lang="ts">
import { Tags } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import { apiFetch } from '#lib/api.ts';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import ExpenseCategoryForm from '#lib/components/ExpenseCategoryForm.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import { rejectWrite, writeErrorMessage } from '#lib/errors.ts';
import { featureAvailable } from '#lib/features.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { expenseCategoriesOptions } from '#lib/queries/expense-categories.ts';
import { qk, serverData, serverDataFailed } from '#lib/query.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let name = $state('');
let rate: number | null = $state(null);
let error = $state('');
let notFound = $state(false);
let deleteConfirmOpen = $state(false);

const slug = $derived(page.params.slug as string);
const listHref = $derived(`/fanfare/${slug}/settings/expense-categories`);
const categoryUrl = $derived(
    `/api/fanfare/${slug}/expense-categories/${page.params.categoryId}`,
);

// Board-only page, and only while the band has expenses on.
$effect(() => {
    if (!featureAvailable(page.data.fanfare, 'expenses')) {
        goto(`/fanfare/${slug}/settings`);
    } else if (!page.data.musician.is_board) {
        goto(listHref);
    }
});

// Same cache entry as the list, which has every category already.
const categoriesQuery = createQuery(() => expenseCategoriesOptions(slug));
const category = $derived(
    categoriesQuery.data?.find((c) => c.id === page.params.categoryId),
);

// What the server holds: never a copy saved on the device days ago.
const confirmed = $derived(
    serverData(categoriesQuery, expenseCategoriesOptions(slug).queryKey),
);
const failed = $derived(
    serverDataFailed(categoriesQuery, expenseCategoriesOptions(slug).queryKey),
);

// Seed the form once. A plain (non-reactive) flag rather than $state: a later
// refetch must not overwrite what the board member is typing.
let seeded = false;
$effect(() => {
    const items = confirmed;
    if (!items || seeded) return;
    seeded = true;
    const found = items.find((c) => c.id === page.params.categoryId);
    if (!found) {
        notFound = true;
        return;
    }
    name = found.name;
    rate = found.rate;
});

// Every claim reads as its category, so the claims lists change with it.
const writeInvalidates = $derived([
    qk.expenseCategories(slug),
    ['expenses'],
    ['expense'],
]);

// A 404 means another board member deleted the category meanwhile: both writes
// then end on the list, which no longer shows it.
const updateCategory = createMutation(() => ({
    mutationFn: async (body: { name: string; rate: number }) => {
        const response = await apiFetch(categoryUrl, {
            method: 'PATCH',
            headers: { 'Content-Type': 'application/json' },
            body: JSON.stringify(body),
        });
        if (!response.ok && response.status !== 404)
            await rejectWrite(response);
    },
    meta: { invalidates: writeInvalidates },
    onSuccess: () => goto(listHref),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.expenseCategories_failedToUpdate);
    },
}));

const deleteCategory = createMutation(() => ({
    mutationFn: async () => {
        const response = await apiFetch(categoryUrl, { method: 'DELETE' });
        if (!response.ok && response.status !== 404)
            await rejectWrite(response);
    },
    meta: { invalidates: writeInvalidates },
    onSuccess: () => goto(listHref),
}));

/** Delete the category and go back to the list. Resolves to why it failed,
 *  for the dialog. */
async function handleDelete(): Promise<string | undefined> {
    if (writesBlocked()) return;
    try {
        await deleteCategory.mutateAsync();
    } catch (err) {
        return writeErrorMessage(err, m.expenseCategories_failedToDelete);
    }
}

// One write at a time: a save and a delete in flight together would race.
const busy = $derived(updateCategory.isPending || deleteCategory.isPending);

/** Save the category's name and share. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (writesBlocked() || rate === null) return;
    error = '';
    updateCategory.mutate({ name: name.trim(), rate });
}
</script>

<svelte:head>
	<title>{category?.name ?? m.settings_expenseCategories()} - {page.data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={category?.name ?? m.settings_expenseCategories()} backHref={listHref} />

<section class="space-y-6">
	{#if failed}
		<LoadFailure retry={() => categoriesQuery.refetch()} />
	{:else if categoriesQuery.isPending || (categoriesQuery.data && !confirmed)}
		<SkeletonList count={2} lines={1} />
	{:else if notFound}
		<EmptyState icon={Tags} message={m.expenseCategories_notFound()} />
	{:else}
		<ExpenseCategoryForm
			bind:name
			bind:rate
			{error}
			submitting={busy}
			submitLabel={m.common_save()}
			onsubmit={handleSubmit}
		/>

		<div class="space-y-2 pt-4 border-t border-surface-200-800">
			<button
				use:writeGuard
				type="button"
				class="btn preset-outlined-error-500 w-full"
				disabled={busy}
				onclick={() => (deleteConfirmOpen = true)}
			>
				{m.expenseCategories_delete()}
			</button>
			<p class="text-sm text-surface-600-400">{m.expenseCategories_deleteHint()}</p>
		</div>
	{/if}
</section>

<ConfirmDialog
	bind:open={deleteConfirmOpen}
	description={m.expenseCategories_deleteConfirm({ name: category?.name ?? '' })}
	confirmLabel={m.common_delete()}
	onConfirm={handleDelete}
/>
