<script lang="ts">
import { Music, Pencil, Plus, Trash2 } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import { flip } from 'svelte/animate';
import { type DndEvent, dragHandleZone, TRIGGERS } from 'svelte-dnd-action';
import { verticalDragAxis } from '#lib/actions/verticalDragAxis.ts';
import { apiFetch } from '#lib/api.ts';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import DragHandle from '#lib/components/DragHandle.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import Fab from '#lib/components/Fab.svelte';
import InstrumentDisc from '#lib/components/InstrumentDisc.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import { rejectWrite, writeErrorMessage } from '#lib/errors.ts';
import { featureAvailable } from '#lib/features.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    type InstrumentItem,
    instrumentsOptions,
} from '#lib/queries/instruments.ts';
import { qk, queryClient } from '#lib/query.ts';
import { page } from '$app/state';

const FLIP_DURATION_MS = 200;

let { data } = $props();

// Shared with the add/edit pages, so creating or renaming an instrument there
// refreshes this list through one invalidation. `instruments` stays reassignable
// (Svelte lets a $derived be overridden) because the drag reorders it locally
// before the server confirms; a later refetch simply restores the server order.
const instrumentsQuery = createQuery(() =>
    instrumentsOptions(page.params.slug as string),
);
let instruments: InstrumentItem[] = $derived(instrumentsQuery.data ?? []);
let error = $state('');

// The edit page only sets the minimum required, so it has nothing left to offer
// a band that turned playability off.
const playabilityOn = $derived(featureAvailable(data.fanfare, 'playability'));

let deleteConfirmOpen = $state(false);
let deleteTarget: { id: string; name: string } | null = $state(null);

const pageActions = $derived(
    data.musician.is_board
        ? [
              {
                  icon: Plus,
                  label: m.instruments_addInstrument(),
                  href: `/fanfare/${page.params.slug}/settings/instruments/new`,
              },
          ]
        : [],
);

// Instruments appear in the band context, in order, and as each musician's
// primary instrument: other pages read them from there.
const writeInvalidates = $derived([
    qk.fanfare(page.params.slug as string),
    qk.musicians(page.params.slug as string),
]);

// Each write carries the band it was sent for: a scope switch keeps this page
// mounted, and a late answer must not land in another band's list.
const deleteMutation = createMutation(() => ({
    mutationFn: async (vars: { slug: string; instrumentId: string }) => {
        const response = await apiFetch(
            `/api/fanfare/${vars.slug}/instruments/${vars.instrumentId}`,
            { method: 'DELETE' },
        );
        if (!response.ok) await rejectWrite(response);
    },
    meta: { invalidates: writeInvalidates },
    onSuccess: (_data, vars) => {
        // Drop it from the shared cache: the add page derives its "kinds still
        // available" list from the same entry.
        queryClient.setQueryData(
            instrumentsOptions(vars.slug).queryKey,
            (old) => (old ?? []).filter((i) => i.id !== vars.instrumentId),
        );
    },
}));

/** Delete the instrument picked, once confirmed. Resolves to why it failed,
 *  for the dialog. */
async function deleteInstrument(): Promise<string | undefined> {
    if (writesBlocked() || !deleteTarget) return;
    try {
        await deleteMutation.mutateAsync({
            slug: page.params.slug as string,
            instrumentId: deleteTarget.id,
        });
    } catch (err) {
        return writeErrorMessage(err, m.instruments_failedToDelete);
    }
    deleteTarget = null;
}

// Snapshot the pre-drag order (taken on the first consider) so a rejected
// reorder rolls back instead of leaving the list out of sync with the server.
let orderBeforeDrag: InstrumentItem[] | null = null;

/** Follow the row being dragged, and remember the order from before it. */
function handleDndConsider(e: CustomEvent<DndEvent<InstrumentItem>>) {
    // A keyboard drop ends with a consider and no finalize: the drag is over.
    if (e.detail.info.trigger === TRIGGERS.DRAG_STOPPED) {
        orderBeforeDrag = null;
    } else if (orderBeforeDrag === null) {
        orderBeforeDrag = [...instruments];
    }
    instruments = e.detail.items;
}

const reorderMutation = createMutation(() => ({
    mutationFn: async (vars: {
        slug: string;
        items: InstrumentItem[];
        previousOrder: InstrumentItem[] | null;
    }) => {
        const response = await apiFetch(
            `/api/fanfare/${vars.slug}/instruments/reorder`,
            {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                    instrument_ids: vars.items.map((i) => i.id),
                }),
            },
        );
        if (!response.ok) await rejectWrite(response);
    },
    meta: { invalidates: writeInvalidates },
    onSuccess: (_data, vars) => {
        // Persist the new order into the cache so a refetch (or the add page)
        // doesn't hand back the pre-drag order.
        queryClient.setQueryData(
            instrumentsOptions(vars.slug).queryKey,
            vars.items,
        );
    },
    onError: (err: Error, vars) => {
        if (vars.slug !== page.params.slug) return;
        if (vars.previousOrder) instruments = vars.previousOrder;
        error = writeErrorMessage(err, m.instruments_failedToReorder);
    },
}));

/** Save the order the user dropped the rows in. */
function handleDndFinalize(e: CustomEvent<{ items: InstrumentItem[] }>) {
    const previousOrder = orderBeforeDrag;
    orderBeforeDrag = null;
    // Dropping already moved the row on screen (the consider handler), so a
    // refused reorder has to be put back — the same rollback a failed request
    // does.
    if (writesBlocked()) {
        if (previousOrder) instruments = previousOrder;
        return;
    }
    instruments = e.detail.items;
    reorderMutation.mutate({
        slug: page.params.slug as string,
        items: e.detail.items,
        previousOrder,
    });
}
</script>

<svelte:head>
	<title>{m.fanfare_navInstruments()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.instruments_heading()} actions={pageActions} backHref={`/fanfare/${page.params.slug}/settings`} />

<section class="space-y-4">
	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}

	{#if instrumentsQuery.isPending}
		<SkeletonList count={3} lines={1} />
	{:else if instrumentsQuery.isError}
		<LoadFailure retry={() => instrumentsQuery.refetch()} compact />
	{:else if instruments.length === 0}
		<EmptyState icon={Music} message={m.instruments_noInstruments()} />
	{:else}
		<div
			class="divide-y divide-surface-200-800"
			use:dragHandleZone={{ items: instruments, flipDurationMs: FLIP_DURATION_MS, dragDisabled: !data.musician.is_board, dropTargetStyle: {}, zoneTabIndex: -1 }} use:verticalDragAxis
			onconsider={handleDndConsider}
			onfinalize={handleDndFinalize}
		>
			{#each instruments as instrument (instrument.id)}
				<div animate:flip={{ duration: FLIP_DURATION_MS }}>
					<div class="flex justify-between items-center gap-2 py-3">
						<div class="flex items-center gap-2 min-w-0">
							{#if data.musician.is_board}
								<DragHandle name={instrumentKindLabel(instrument.kind)} />
							{/if}
							<InstrumentDisc kind={instrument.kind} size={36} />
							<div class="min-w-0">
								<span class="block font-semibold truncate">{instrumentKindLabel(instrument.kind)}</span>
								<p class="text-sm text-surface-500">
									{m.instruments_musicianCount({ count: instrument.musician_count })}{#if instrument.minimum_required != null}{' · '}{m.instruments_minBadge({ count: instrument.minimum_required })}{/if}
								</p>
							</div>
						</div>
						{#if data.musician.is_board}
							<div class="flex items-center gap-1 shrink-0">
								{#if playabilityOn}
									<Tooltip label={m.common_edit()}>
										{#snippet trigger(attrs)}
											<a
												{...attrs}
												use:writeGuard
												href="/fanfare/{page.params.slug}/settings/instruments/{instrument.id}/edit"
												class="flex items-center justify-center size-11 pointer-coarse:size-12 rounded-lg text-surface-500 hover:bg-surface-100-900 transition-colors"
												aria-label={m.common_edit()}
											>
												<Pencil size={18} />
											</a>
										{/snippet}
									</Tooltip>
								{/if}
								<!-- Everyone plays: the last instrument stays, and the server
								     refuses to remove it. -->
								{#if instruments.length > 1}
									<Tooltip label={m.common_delete()}>
										{#snippet trigger(attrs)}
											<button
												{...attrs}
												type="button"
												class="flex items-center justify-center size-11 pointer-coarse:size-12 rounded-lg text-error-600-400 hover:bg-error-500/10 transition-colors"
												aria-label={m.common_delete()}
												onclick={() => { deleteTarget = { id: instrument.id, name: instrumentKindLabel(instrument.kind) }; deleteConfirmOpen = true; }}
											>
												<Trash2 size={18} />
											</button>
										{/snippet}
									</Tooltip>
								{/if}
							</div>
						{/if}
					</div>
				</div>
			{/each}
		</div>
	{/if}
</section>

{#if data.musician.is_board}
	<Fab href="/fanfare/{page.params.slug}/settings/instruments/new" label={m.instruments_addInstrument()} />
{/if}

<ConfirmDialog
	bind:open={deleteConfirmOpen}
	description={deleteTarget ? m.instruments_deleteConfirm({ name: deleteTarget.name }) : ''}
	confirmLabel={m.common_delete()}
	onConfirm={deleteInstrument}
/>
