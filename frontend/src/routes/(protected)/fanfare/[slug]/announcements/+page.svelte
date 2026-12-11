<script lang="ts">
import { Megaphone, Plus } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import { onMount } from 'svelte';
import { hasTwoPanes } from '#lib/breakpoints.ts';
import EmptyState from '#lib/components/EmptyState.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import * as m from '#lib/paraglide/messages.js';
import { announcementsProbeOptions } from '#lib/queries/probes.ts';
import { apiQuery, qk } from '#lib/query.ts';
import { badges } from '#lib/stores/badges.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { page } from '$app/state';

const { data } = $props();

onMount(() => {
    badges.markAnnouncementsRead(page.params.slug as string);
});

// The header and the empty pane offer the same creation.
const newHref = $derived(`/fanfare/${data.fanfare.slug}/announcements/new`);
const headerActions: HeaderAction[] = $derived(
    data.musician.is_board
        ? [
              {
                  icon: Plus,
                  label: m.announcements_newAnnouncement(),
                  href: newHref,
              },
          ]
        : [],
);

// With two panes the empty detail pane says when the section has no items yet,
// and offers to create one either way, as the sheet-music pane does. Nothing is
// shown until the emptiness check resolves, so the hint never flashes before
// the words of an empty section.
// The key is spelled out rather than taken from qk.announcements(): that one is
// the AnnouncementList's paginated entry, and the two payload shapes must not
// share it.
const twoPanes = hasTwoPanes();
const emptyProbe = createQuery(() => ({
    ...announcementsProbeOptions(data.fanfare.slug),
    enabled: twoPanes,
}));
// Undefined while loading (or on error) reads as "not empty", so an offline
// failure lands on the neutral hint exactly as the old catch branch did.
const sectionEmpty = $derived((emptyProbe.data?.items?.length ?? 1) === 0);
// Settled either way (success or error). A disabled query stays pending, so on
// mobile this is false and the whole block stays hidden, as before.
const resolved = $derived(twoPanes && !emptyProbe.isPending);
</script>

<svelte:head>
	<title>{m.announcements_heading()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.announcements_heading()} actions={headerActions} />

{#if resolved}
	<EmptyState icon={Megaphone} message={sectionEmpty ? m.announcements_noAnnouncements() : m.announcements_selectHint()}>
		{#if data.musician.is_board}
			<PaneCreate href={newHref} label={m.announcements_newAnnouncement()} />
		{/if}
	</EmptyState>
{/if}
