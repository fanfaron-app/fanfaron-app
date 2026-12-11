<script lang="ts">
import { CalendarDays, Plus } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import { hasTwoPanes } from '#lib/breakpoints.ts';
import EmptyState from '#lib/components/EmptyState.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import { getEventListActions } from '#lib/event-list-actions.ts';
import * as m from '#lib/paraglide/messages.js';
import { eventsProbeOptions } from '#lib/queries/probes.ts';
import { apiQuery, qk } from '#lib/query.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';

const { data } = $props();

const listTitle = m.fanfare_navEvents();
const listActions = getEventListActions();
// The header and the empty pane offer the same creation.
const newHref = $derived(`/fanfare/${data.fanfare.slug}/events/new`);
const headerActions: HeaderAction[] = $derived([
    ...listActions(),
    ...(data.musician.is_board
        ? [
              {
                  icon: Plus,
                  label: m.events_newEvent(),
                  href: newHref,
              },
          ]
        : []),
]);

// With two panes the empty detail pane says when the section has no items yet,
// and offers to create one either way, as the sheet-music pane does. Its own cache key, distinct from
// the paginated list's: the two payload shapes must not share an entry.
const twoPanes = hasTwoPanes();
const emptyProbe = createQuery(() => ({
    ...eventsProbeOptions(data.fanfare.slug),
    enabled: twoPanes,
}));
// Undefined while loading (or on error) reads as "not empty": the hint shows
// until the answer.
const sectionEmpty = $derived((emptyProbe.data?.items?.length ?? 1) === 0);
</script>

<svelte:head>
	<title>{listTitle} - {data.fanfare.name} - Fanfaron.app</title>
</svelte:head>

<PageHeader title={listTitle} actions={headerActions} />

<EmptyState icon={CalendarDays} message={sectionEmpty ? m.events_noEvents() : m.events_selectHint()}>
	{#if data.musician.is_board}
		<PaneCreate href={newHref} label={m.events_newEvent()} />
	{/if}
</EmptyState>
