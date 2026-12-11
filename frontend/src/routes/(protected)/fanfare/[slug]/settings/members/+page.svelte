<script lang="ts">
import { Plus, Shirt, Users } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import EmptyState from '#lib/components/EmptyState.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import * as m from '#lib/paraglide/messages.js';
import type { MusicianItem } from '#lib/queries/musicians.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { memberSummary } from '#lib/stores/memberSummary.svelte.ts';
import { page } from '$app/state';

let { data } = $props();

const slug = $derived(page.params.slug as string);
const isBoard = $derived(data.musician.is_board);
// Shares the master's query key, so the count reflects the same cached list.
const query = createQuery(() => musiciansOptions(slug));
const activeCount = $derived(
    (query.data ?? []).filter((mu) => !mu.is_pending && !mu.has_left).length,
);

// The same two actions as the two-pane header in +layout, which this one
// stands in for on a single-pane screen. The dialog itself is mounted there.
const headerActions: HeaderAction[] = $derived(
    isBoard
        ? [
              {
                  icon: Shirt,
                  label: m.musicians_summary(),
                  onclick: () => {
                      memberSummary.open = true;
                  },
                  primary: true,
                  offlineSafe: true,
              },
              {
                  icon: Plus,
                  label: m.musicians_inviteMusician(),
                  href: `/fanfare/${slug}/settings/members/invite`,
              },
          ]
        : [],
);
</script>

<svelte:head>
	<title>{m.fanfare_navMembers()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader
	title={m.musicians_members({ count: activeCount })}
	actions={headerActions}
	backHref={`/fanfare/${slug}/settings`}
/>

<!-- Desktop placeholder; the detail pane is hidden on mobile (master fills it),
     so this only shows on desktop and fills the pane to center vertically. -->
<EmptyState icon={Users} message={m.musicians_selectHint()} />
