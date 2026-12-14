<script lang="ts">
import { ListMusic, Plus } from '@lucide/svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import * as m from '#lib/paraglide/messages.js';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { setlistSearch } from '#lib/stores/setlistSearch.svelte.ts';

const { data } = $props();

// Only the board creates setlists, as the layout's header and Fab say.
const headerActions: HeaderAction[] = $derived([
    setlistSearch.archivesToggle(),
    ...(data.musician?.is_board
        ? [
              {
                  icon: Plus,
                  label: m.setlists_newSetlist(),
                  href: `/fanfare/${data.fanfare.slug}/partitions/setlists/new`,
              },
          ]
        : []),
]);
</script>

<svelte:head>
	<title>{m.setlists_heading()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<!-- The section's name, as on the Pieces tab: the tabs say which one is shown,
     and a title that changed with them would cross-fade on every switch. -->
<PageHeader
	title={setlistSearch.showArchived ? m.partitions_headingArchived() : m.partitions_heading()}
	actions={headerActions}
	search={setlistSearch}
/>

<EmptyState icon={ListMusic} message={m.setlists_selectHint()}>
	{#if data.musician?.is_board}
		<PaneCreate href="/fanfare/{data.fanfare.slug}/partitions/setlists/new" label={m.setlists_newSetlist()} />
	{/if}
</EmptyState>
