<script lang="ts">
import { createMutation, createQuery } from '@tanstack/svelte-query';
import { untrack } from 'svelte';
import { apiFetch } from '#lib/api.ts';
import InstrumentRow from '#lib/components/InstrumentRow.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PickerField from '#lib/components/PickerField.svelte';
import { rejectWrite, writeErrorMessage } from '#lib/errors.ts';
import { featureAvailable } from '#lib/features.ts';
import { INSTRUMENT_KINDS, instrumentKindLabel } from '#lib/instruments.ts';
import { writeGuard, writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { instrumentsOptions } from '#lib/queries/instruments.ts';
import { qk, serverData, serverDataFailed } from '#lib/query.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

let kind = $state('');
let minimum = $state('');
let error = $state('');

const playabilityOn = $derived(
    featureAvailable(page.data.fanfare, 'playability'),
);

// Same cache entry as the instruments list, so adding one here refreshes it.
const instrumentsQuery = createQuery(() =>
    instrumentsOptions(page.params.slug as string),
);
const activeKinds = $derived((instrumentsQuery.data ?? []).map((i) => i.kind));
const loading = $derived(instrumentsQuery.isPending);

// Only instruments not already in the fanfare's list can be added.
let availableKinds = $derived(
    INSTRUMENT_KINDS.filter((k) => !activeKinds.includes(k)),
);

// Default to the first available kind once the list is known. Seeded once,
// with a plain flag: the list refetches when an instrument is added, and the
// kind just created must not be swapped for the next one before the page
// leaves. `kind` is read through untrack so this effect depends on the fetched
// kinds only.
// Never from a copy saved on the device, which may lack the kinds added since.
let seeded = false;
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
$effect(() => {
    const waiting =
        instrumentsQuery.isPending || (!!instrumentsQuery.data && !confirmed);
    if (waiting || seeded) return;
    const kinds = activeKinds;
    seeded = true;
    untrack(() => {
        if (!kind || kinds.includes(kind)) {
            kind = INSTRUMENT_KINDS.find((k) => !kinds.includes(k)) ?? '';
        }
    });
});

// The band context lists the instruments too: other pages read it from there.
const createInstrument = createMutation(() => ({
    mutationFn: async (body: Record<string, unknown>) => {
        const response = await apiFetch(
            `/api/fanfare/${page.params.slug}/instruments`,
            {
                method: 'POST',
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
        goto(`/fanfare/${page.params.slug}/settings/instruments`);
    },
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.instruments_failedToCreate);
    },
}));
const submitting = $derived(createInstrument.isPending);

/** Add the chosen instrument, with its minimum when one is set. */
function handleSubmit(e: SubmitEvent) {
    e.preventDefault();
    if (writesBlocked()) return;
    // The submit button waits for a kind: a picker is not a form control, and
    // `required` no longer stops the submit.
    if (!kind) return;
    error = '';

    const body: Record<string, unknown> = { kind };
    const min = parseInt(minimum, 10);
    if (!Number.isNaN(min) && min >= 1) {
        body.minimum_required = min;
    }
    createInstrument.mutate(body);
}
</script>

<svelte:head>
	<title>{m.instruments_addInstrument()} - {page.data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.instruments_addInstrument()} backHref={`/fanfare/${page.params.slug}/settings/instruments`} />

<section class="space-y-4">
	{#if failed}
		<LoadFailure retry={() => instrumentsQuery.refetch()} />
	{:else if !loading && availableKinds.length === 0}
		<div class="card preset-filled-surface-100-900 p-6 text-center">
			<p class="text-surface-500">{m.instruments_allActivated()}</p>
		</div>
	{:else}
		<form onsubmit={handleSubmit} class="space-y-4">
			<PickerField
				label={m.instruments_instrument()}
				title={m.instruments_instrument()}
				groups={[{ items: availableKinds }]}
				value={kind}
				onpick={(picked) => { kind = picked; }}
				itemId={(k) => k}
				itemLabel={instrumentKindLabel}
			>
				{#snippet item(k)}
					<InstrumentRow kind={k} />
				{/snippet}
			</PickerField>

			{#if playabilityOn}
				<label class="label">
					<span class="field-label">{m.instruments_minRequired()}</span>
					<input
						type="number"
						bind:value={minimum}
						min="0"
						class="input"
						placeholder={m.instruments_minPlaceholder()}
					/>
				</label>
			{/if}

			{#if error}
				<p class="text-error-600-400 text-sm" role="alert">{error}</p>
			{/if}

			<button
				use:writeGuard
				type="submit"
				class="btn preset-filled-primary-500 w-full"
				disabled={submitting || !kind}
			>
				{submitting ? m.instruments_adding() : m.common_add()}
			</button>
		</form>
	{/if}
</section>
