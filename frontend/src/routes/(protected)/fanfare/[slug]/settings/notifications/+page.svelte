<script lang="ts">
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { featureAvailable } from '#lib/features.ts';
import { writeJson } from '#lib/mutations/write.ts';
import * as m from '#lib/paraglide/messages.js';
import { apiQuery, qk, queryClient } from '#lib/query.ts';
import { page } from '$app/state';

const { data } = $props();

const slug = $derived(page.params.slug as string);
let error = $state('');

interface NotificationPrefs {
    events: boolean;
    announcements: boolean;
    expenses: boolean;
    management: boolean;
    /** Missing from a server older than the toggle: on, as it starts. */
    pieces?: boolean;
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

// A category shows only while the band uses what it is about; personal
// notifications (role/status changes) are never listed here because they
// cannot be muted.
const notifCategories = $derived([
    { key: 'events' as const, label: m.profile_notifEvents() },
    { key: 'announcements' as const, label: m.profile_notifAnnouncements() },
    ...(featureAvailable(data.fanfare, 'partitions')
        ? [{ key: 'pieces' as const, label: m.profile_notifPieces() }]
        : []),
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
</script>

<svelte:head>
	<title>{m.settings_notifications()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.settings_notifications()} backHref={`/fanfare/${slug}/settings`} />

<section class="space-y-3" aria-label={m.settings_notifications()}>
	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}
	<p class="text-sm text-surface-600-400">{m.settings_notificationsHint()}</p>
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
				checked={notifPrefs[key] ?? true}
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
</section>
