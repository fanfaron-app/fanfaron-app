<script lang="ts">
import { createMutation } from '@tanstack/svelte-query';
import { apiFetch } from '#lib/api.ts';
import ExpenseCategoryForm from '#lib/components/ExpenseCategoryForm.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { rejectWrite, writeErrorMessage } from '#lib/errors.ts';
import { featureAvailable } from '#lib/features.ts';
import { writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { qk } from '#lib/query.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let name = $state('');
// A new category reimburses in full until the board says otherwise.
let rate: number | null = $state(100);
let error = $state('');

const listHref = $derived(
    `/fanfare/${page.params.slug}/settings/expense-categories`,
);

// Board-only page, and only while the band has expenses on.
$effect(() => {
    if (!featureAvailable(page.data.fanfare, 'expenses')) {
        goto(`/fanfare/${page.params.slug}/settings`);
    } else if (!page.data.musician.is_board) {
        goto(listHref);
    }
});

const createCategory = createMutation(() => ({
    mutationFn: async (body: { name: string; rate: number }) => {
        const response = await apiFetch(
            `/api/fanfare/${page.params.slug}/expense-categories`,
            {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            },
        );
        if (!response.ok) await rejectWrite(response);
    },
    meta: { invalidates: [qk.expenseCategories(page.params.slug as string)] },
    onSuccess: () => goto(listHref),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.expenseCategories_failedToCreate);
    },
}));

/** Add the category with its name and share. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (writesBlocked() || rate === null) return;
    error = '';
    createCategory.mutate({ name: name.trim(), rate });
}
</script>

<svelte:head>
	<title>{m.expenseCategories_add()} - {page.data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.expenseCategories_add()} backHref={listHref} />

<section>
	<ExpenseCategoryForm
		bind:name
		bind:rate
		{error}
		submitting={createCategory.isPending}
		submitLabel={m.common_add()}
		onsubmit={handleSubmit}
	/>
</section>
