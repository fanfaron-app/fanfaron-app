<script lang="ts">
import { Plus, ReceiptEuro } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import { hasTwoPanes } from '#lib/breakpoints.ts';
import EmptyState from '#lib/components/EmptyState.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import * as m from '#lib/paraglide/messages.js';
import { expensesProbeOptions } from '#lib/queries/probes.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';

let { data } = $props();

const slug = $derived(data.fanfare.slug);

const headerActions: HeaderAction[] = $derived([
    {
        icon: Plus,
        label: m.expenses_newExpense(),
        href: `/fanfare/${slug}/expenses/new`,
    },
]);

// With two panes the empty detail pane says when the section has no items yet,
// and offers to create one either way, as the sheet-music pane does. Its own cache key, distinct from
// the paginated list's: the two payload shapes must not share an entry. The
// by-event and by-musician panes probe the same key, so it costs one request.
const twoPanes = hasTwoPanes();
const emptyProbe = createQuery(() => ({
    ...expensesProbeOptions(slug),
    enabled: twoPanes,
}));
// Undefined while loading (or on error) reads as "not empty": the hint shows
// until the answer.
const sectionEmpty = $derived((emptyProbe.data?.items?.length ?? 1) === 0);
</script>

<svelte:head>
	<title>{m.expenses_heading()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.expenses_heading()} actions={headerActions} />

<EmptyState icon={ReceiptEuro} message={sectionEmpty ? m.expenses_noExpenses() : m.expenses_selectHint()}>
	<PaneCreate href="/fanfare/{slug}/expenses/new" label={m.expenses_newExpense()} />
</EmptyState>
