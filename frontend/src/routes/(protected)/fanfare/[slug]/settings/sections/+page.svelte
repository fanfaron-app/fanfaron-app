<script lang="ts">
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { createMutation } from '@tanstack/svelte-query';
import PageHeader from '#lib/components/PageHeader.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import {
    FEATURE_TOGGLE_FIELDS,
    type FeatureFlags,
    featureLabel,
} from '#lib/features.ts';
import { type BandSettings, updateBandOptions } from '#lib/mutations/band.ts';
import { writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { auth } from '#lib/stores/auth.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const { data } = $props();

const slug = $derived(page.params.slug as string);

// Board-only page: a plain member is sent back to the settings hub.
$effect(() => {
    if (!data.musician.is_board) goto(`/fanfare/${slug}/settings`);
});

// svelte-ignore state_referenced_locally
let features = $state<FeatureFlags>({
    announcements_enabled: data.fanfare.announcements_enabled,
    events_enabled: data.fanfare.events_enabled,
    partitions_enabled: data.fanfare.partitions_enabled,
    setlists_enabled: data.fanfare.setlists_enabled,
    expenses_enabled: data.fanfare.expenses_enabled,
    playability_enabled: data.fanfare.playability_enabled,
});
let error = $state('');

// This page persists across a scope switch that keeps the sub-route, so the
// $state above (seeded once) would otherwise show the previous band's toggles.
// Re-seed from the reloaded band whenever it changes.
// svelte-ignore state_referenced_locally
let seededSlug = slug;
$effect(() => {
    if (seededSlug === slug) return;
    seededSlug = slug;
    features = {
        announcements_enabled: data.fanfare.announcements_enabled,
        events_enabled: data.fanfare.events_enabled,
        partitions_enabled: data.fanfare.partitions_enabled,
        setlists_enabled: data.fanfare.setlists_enabled,
        expenses_enabled: data.fanfare.expenses_enabled,
        playability_enabled: data.fanfare.playability_enabled,
    };
});

const featureSections = FEATURE_TOGGLE_FIELDS.map((f) => ({
    ...f,
    label: featureLabel(f.key),
}));

const sectionMutation = createMutation(() => ({
    ...updateBandOptions(slug),
    // A toggle rewrites what the API answers, not just what the navigation
    // shows: playability strips the indicators off event details and the
    // minimums off instruments, and a disabled section drops out of the
    // aggregated lists. So every cached query is marked stale, rather than
    // leaving a 30-second window of pre-toggle screens.
    meta: { invalidates: [[]] },
    onSuccess: () => {
        auth.check(true);
    },
    onError: (err: Error, settings: BandSettings) => {
        error = writeErrorMessage(err, m.settings_failedToSave);
        for (const [key, value] of Object.entries(settings)) {
            features[key as keyof FeatureFlags] = !value;
        }
    },
}));

/** Toggle a section for the band, reverting the switch on failure. */
function toggleFeature(key: keyof FeatureFlags, value: boolean) {
    if (writesBlocked()) return;
    error = '';
    sectionMutation.mutate({ [key]: value });
}
</script>

<svelte:head>
	<title>{m.settings_sections()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.settings_sections()} backHref={`/fanfare/${slug}/settings`} />

<section class="space-y-6">
	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}

	<div class="space-y-3">
		<p class="text-sm text-surface-500">{m.settings_sectionsHint()}</p>
		{#each featureSections as { key, label, dep } (key)}
			{@const locked = dep ? !features[dep] : false}
			<Switch
				checked={features[key]}
				disabled={locked}
				onCheckedChange={(e) => {
					features[key] = e.checked;
					toggleFeature(key, e.checked);
				}}
				class="flex items-center justify-between gap-3 {dep ? 'ml-6' : ''}"
			>
				<Switch.Label class="text-sm">{label}</Switch.Label>
				<Switch.Control>
					<Switch.Thumb />
				</Switch.Control>
				<Switch.HiddenInput />
			</Switch>
		{/each}
	</div>
</section>
