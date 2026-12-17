<script lang="ts">
import { Music } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import { apiFetch } from '#lib/api.ts';
import EmptyState from '#lib/components/EmptyState.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import { rejectWrite, writeErrorMessage } from '#lib/errors.ts';
import { featureAvailable } from '#lib/features.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { instrumentsOptions } from '#lib/queries/instruments.ts';
import { qk, serverData, serverDataFailed } from '#lib/query.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let kind = $state('');
let minimum = $state('');
let error = $state('');
let notFound = $state(false);

const instrumentsHref = $derived(
    `/fanfare/${page.params.slug}/settings/instruments`,
);

// The minimum required is all this page sets, so a band with playability off is
// sent back to the list rather than shown a form the server would reject.
$effect(() => {
    if (!featureAvailable(page.data.fanfare, 'playability'))
        goto(instrumentsHref);
});

// Same cache entry as the instruments list and the add page.
const instrumentsQuery = createQuery(() =>
    instrumentsOptions(page.params.slug as string),
);
// What the server holds: never a copy saved on the device days ago.
const confirmed = $derived(
    serverData(
        instrumentsQuery,
        instrumentsOptions(page.params.slug as string).queryKey,
    ),
);
const failed = $derived(
    serverDataFailed(
        instrumentsQuery,
        instrumentsOptions(page.params.slug as string).queryKey,
    ),
);
const loading = $derived(
    instrumentsQuery.isPending || (!!instrumentsQuery.data && !confirmed),
);

// Seed the form once. A plain (non-reactive) flag rather than $state: a later
// refetch must not re-run this and overwrite what the user is typing.
let seeded = false;
$effect(() => {
    const items = confirmed;
    if (!items || seeded) return;
    seeded = true;
    const found = items.find((i) => i.id === page.params.instrumentId);
    if (!found) {
        notFound = true;
        return;
    }
    kind = found.kind;
    minimum =
        found.minimum_required != null ? String(found.minimum_required) : '';
});

// The band context lists the instruments too: other pages read it from there.
const updateInstrument = createMutation(() => ({
    mutationFn: async (body: { minimum_required: number }) => {
        const response = await apiFetch(
            `/api/fanfare/${page.params.slug}/instruments/${page.params.instrumentId}`,
            {
                method: 'PUT',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            },
        );
        if (!response.ok) {
            await rejectWrite(response);
        }
    },
    meta: {
        invalidates: [
            qk.instruments(page.params.slug as string),
            qk.fanfare(page.params.slug as string),
        ],
    },
    onSuccess: () => {
        goto(instrumentsHref);
    },
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.instruments_failedToUpdate);
    },
}));
const submitting = $derived(updateInstrument.isPending);

/** Save the minimum required for this instrument. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (writesBlocked()) return;
    error = '';

    // A minimum below 1 (or blank) removes the pupitre, matching the backend.
    const min = parseInt(minimum, 10);
    updateInstrument.mutate({
        minimum_required: !Number.isNaN(min) && min >= 1 ? min : 0,
    });
}
</script>

<svelte:head>
	<title>{m.instruments_editInstrument()} - {page.data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.instruments_editInstrument()} backHref={instrumentsHref} />

<section class="space-y-4">
	{#if failed}
		<LoadFailure retry={() => instrumentsQuery.refetch()} />
	{:else if loading}
		<SkeletonList count={2} lines={1} />
	{:else if notFound}
		<EmptyState icon={Music} message={m.instruments_failedToUpdate()} />
	{:else}
		<form onsubmit={handleSubmit} class="space-y-4">
			<label class="label" for="edit-instrument-kind">
				<span class="field-label">{m.instruments_instrument()}</span>
				<input
					id="edit-instrument-kind"
					class="input"
					value={instrumentKindLabel(kind)}
					disabled
				/>
			</label>

			<label class="label" for="edit-minimum">
				<span class="field-label">{m.instruments_minRequired()}</span>
				<input
					id="edit-minimum"
					type="number"
					bind:value={minimum}
					min="0"
					class="input"
					placeholder={m.instruments_minPlaceholder()}
				/>
			</label>

			{#if error}
				<p class="text-error-600-400 text-sm" role="alert">{error}</p>
			{/if}

			<button
				use:writeGuard
				type="submit"
				class="btn preset-filled-primary-500 w-full"
				disabled={submitting}
			>
				{submitting ? m.profile_saving() : m.common_save()}
			</button>
		</form>
	{/if}
</section>
