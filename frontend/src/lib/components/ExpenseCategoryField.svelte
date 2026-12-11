<script lang="ts">
// The category of a claim, picked from the band's list in a sheet. "No category"
// comes first: a claim does not need one.
import { createQuery } from '@tanstack/svelte-query';
import PickerField from '#lib/components/PickerField.svelte';
import { formatPercent } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    type ExpenseCategory,
    expenseCategoriesOptions,
} from '#lib/queries/expense-categories.ts';

interface Props {
    slug: string;
    /** The chosen category id, or '' for none. */
    value: string;
    /** The category the claim already has, shown while the list loads. */
    current?: ExpenseCategory | null;
    onpick: (id: string) => void;
}

const { slug, value, current = null, onpick }: Props = $props();

interface Choice {
    id: string;
    name: string;
    rate: number | null;
}

const categoriesQuery = createQuery(() => expenseCategoriesOptions(slug));

// Until the list arrives, offline for one, the claim's own category stands in
// for it: the field must not read "No category" for a claim that has one.
const categories = $derived(categoriesQuery.data ?? (current ? [current] : []));

const groups = $derived([
    {
        items: [
            { id: '', name: m.expenses_noCategory(), rate: null },
            ...categories,
        ] satisfies Choice[],
    },
]);
</script>

<PickerField
	label={m.expenses_category()}
	title={m.expenses_categoryTitle()}
	{groups}
	{value}
	placeholder={m.expenses_noCategory()}
	itemId={(choice: Choice) => choice.id}
	itemLabel={(choice: Choice) => choice.name}
	{onpick}
>
	{#snippet item(choice: Choice)}
		<span class="flex items-center justify-between gap-3 w-full">
			<span class="truncate text-sm">{choice.name}</span>
			{#if choice.rate !== null}
				<span class="text-sm text-surface-600-400 shrink-0">{formatPercent(choice.rate)}</span>
			{/if}
		</span>
	{/snippet}
</PickerField>
