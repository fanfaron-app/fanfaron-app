<script lang="ts">
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import InstrumentPickerField from '#lib/components/InstrumentPickerField.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import {
    type MusicianUpdate,
    updateMusicianOptions,
} from '#lib/mutations/musicians.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { apiQuery, qk, queryClient } from '#lib/query.ts';
import { auth } from '#lib/stores/auth.ts';
import { page } from '$app/state';

const { data } = $props();

const slug = $derived(page.params.slug as string);
let error = $state('');

interface NotificationPrefs {
    events: boolean;
    announcements: boolean;
    expenses: boolean;
    management: boolean;
}

// Keyed by band, so a scope switch that keeps this sub-route refetches on its
// own — no manual reload effect needed.
const notifQuery = createQuery(() => ({
    queryKey: qk.notificationPreferences(slug),
    queryFn: () =>
        apiQuery<NotificationPrefs>(
            `/api/fanfare/${slug}/notification-preferences`,
        ),
}));
const notifPrefs = $derived(notifQuery.data ?? null);

// Contact-sharing flags come from the membership loaded by the layout; mirror
// them locally for optimistic toggling. Seeded with the model defaults (email
// shared, phone opt-in) and re-synced from data below, including on band change.
let sharing = $state({ share_email: true, share_phone: false });

// Expenses notifications only make sense when the band uses the expenses
// feature; personal notifications (role/status changes) are never listed here
// because they cannot be muted.
const notifCategories = $derived([
    { key: 'events' as const, label: m.profile_notifEvents() },
    { key: 'announcements' as const, label: m.profile_notifAnnouncements() },
    ...(data.fanfare.expenses_enabled
        ? [{ key: 'expenses' as const, label: m.profile_notifExpenses() }]
        : []),
    { key: 'management' as const, label: m.profile_notifManagement() },
]);

/** Flip one notification toggle: optimistic in the cache, rolled back on failure. */
const notifToggle = createMutation(() => ({
    scope: { id: `notif-prefs-${slug}` },
    mutationFn: (vars: { key: keyof NotificationPrefs; value: boolean }) =>
        writeJson('PATCH', `/api/fanfare/${slug}/notification-preferences`, {
            [vars.key]: vars.value,
        }),
    onMutate: (vars) => {
        error = '';
        const key = qk.notificationPreferences(slug);
        const previous = queryClient.getQueryData<NotificationPrefs>(key);
        queryClient.setQueryData<NotificationPrefs>(key, (old) =>
            old ? { ...old, [vars.key]: vars.value } : old,
        );
        return { previous };
    },
    onError: (err, _vars, context) => {
        if (context?.previous) {
            queryClient.setQueryData(
                qk.notificationPreferences(slug),
                context.previous,
            );
        }
        error = writeErrorMessage(err, m.profile_failedToUpdatePreference);
    },
}));

$effect(() => {
    sharing = {
        share_email: data.musician.share_email,
        share_phone: data.musician.share_phone,
    };
});

// The signed-in member's own membership: its fields are part of the band
// context and of the roster.
const instrumentMutation = createMutation(() => ({
    ...updateMusicianOptions(slug, 'me'),
    // Two quick picks are sent in order: the last one shown is the one kept.
    scope: { id: 'my-instrument' },
    // The instruments list counts the musicians of each instrument.
    meta: {
        invalidates: [
            qk.fanfare(slug),
            qk.musicians(slug),
            qk.instruments(slug),
        ],
    },
    onSuccess: () => auth.check(true),
    onError: (err: Error) => {
        myInstrument = data.musician.primary_instrument_id ?? '';
        error = writeErrorMessage(err, m.profile_failedToUpdateInstrument);
    },
}));

// Shown as soon as it is picked: the band context, which it comes from,
// reloads after the save.
let myInstrument = $derived(data.musician.primary_instrument_id ?? '');

/** Set this member's primary instrument for the band. */
function updateInstrument(instrumentId: string | null) {
    if (blockedOffline()) return;
    error = '';
    myInstrument = instrumentId ?? '';
    instrumentMutation.mutate({ primary_instrument_id: instrumentId });
}

const sharingMutation = createMutation(() => ({
    ...updateMusicianOptions(slug, 'me'),
    meta: { invalidates: [qk.fanfare(slug), qk.musicians(slug)] },
    onError: (err: Error, update: MusicianUpdate) => {
        error = writeErrorMessage(err, m.profile_failedToUpdatePreference);
        for (const field of ['share_email', 'share_phone'] as const) {
            const value = update[field];
            if (value !== undefined) sharing[field] = !value;
        }
    },
}));

/** Persist a contact-sharing toggle, reverting the optimistic flip on failure. */
function toggleSharing(field: 'share_email' | 'share_phone', value: boolean) {
    if (blockedOffline()) return;
    error = '';
    sharingMutation.mutate({ [field]: value });
}
</script>

<svelte:head>
	<title>{m.settings_myPreferences()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.settings_myPreferences()} backHref={`/fanfare/${slug}/settings`} />

<section class="space-y-6">
	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}

	<InstrumentPickerField
		label={m.bandPreferences_myInstrument()}
		instruments={data.instruments}
		value={myInstrument}
		onpick={(instrumentId) => updateInstrument(instrumentId || null)}
	/>

	<div class="space-y-3 border-t border-surface-200-800 pt-6">
		<h2 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400">{m.profile_notificationPreferences()}</h2>
		{#if notifQuery.isPending}
			<div class="space-y-3 animate-pulse">
				{#each Array(3) as _}
					<div class="h-8 bg-surface-200-800 rounded w-full"></div>
				{/each}
			</div>
		{:else if notifQuery.isError}
			<LoadFailure retry={() => notifQuery.refetch()} compact />
		{:else if notifPrefs}
			{#each notifCategories as { key, label } (key)}
				<Switch
					checked={notifPrefs[key]}
					onCheckedChange={(e) => notifToggle.mutate({ key, value: e.checked })}
					class="flex items-center justify-between gap-3"
				>
					<Switch.Label class="text-sm">{label}</Switch.Label>
					<Switch.Control>
						<Switch.Thumb />
					</Switch.Control>
					<Switch.HiddenInput />
				</Switch>
			{/each}
		{/if}
	</div>

	<div class="space-y-3 border-t border-surface-200-800 pt-6">
		<div class="space-y-1">
			<h2 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400">{m.bandPreferences_contactSharing()}</h2>
			<p class="text-sm text-surface-600-400">{m.bandPreferences_contactSharingHint()}</p>
		</div>
		<Switch
			checked={sharing.share_email}
			onCheckedChange={(e) => {
				sharing.share_email = e.checked;
				toggleSharing('share_email', e.checked);
			}}
			class="flex items-center justify-between gap-3"
		>
			<Switch.Label class="text-sm">{m.bandPreferences_shareEmail()}</Switch.Label>
			<Switch.Control>
				<Switch.Thumb />
			</Switch.Control>
			<Switch.HiddenInput />
		</Switch>
		<Switch
			checked={sharing.share_phone}
			onCheckedChange={(e) => {
				sharing.share_phone = e.checked;
				toggleSharing('share_phone', e.checked);
			}}
			class="flex items-center justify-between gap-3"
		>
			<Switch.Label class="text-sm">{m.bandPreferences_sharePhone()}</Switch.Label>
			<Switch.Control>
				<Switch.Thumb />
			</Switch.Control>
			<Switch.HiddenInput />
		</Switch>
	</div>
</section>
