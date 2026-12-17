<script lang="ts" module>
export type PartitionView = 'pieces' | 'setlists';
</script>

<script lang="ts">
import { FileMusic, ListMusic } from '@lucide/svelte';
import { page } from '$app/state';
import PieceList from '#lib/components/PieceList.svelte';
import SectionTabs, { type SectionTab } from '#lib/components/SectionTabs.svelte';
import SetlistList from '#lib/components/SetlistList.svelte';
import SetlistReadingList from '#lib/components/SetlistReadingList.svelte';
import SwipeContainer from '#lib/components/SwipeContainer.svelte';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** The band whose library is shown. The two tabs ignore it in aggregated
     *  mode and hit the cross-band endpoints instead, but the tunes of an open
     *  setlist always belong to one band. */
    fanfareSlug: string;
    /** Which tab is open, or the tunes of a setlist being read — a mode with no
     *  tabs of its own, reached from the setlists tab. */
    mode: PartitionView | 'reading';
    /** Setlists are opt-in: with nobody able to use them there is a single view
     *  and no tab bar, and the tab would only strand the reader on a route that
     *  redirects away. */
    showSetlists: boolean;
    /** Aggregated "all bands" mode. */
    aggregated?: boolean;
    readingSetlistId?: string;
    readingPos?: number;
    /** The piece open beside the list is archived. Undefined while it
     *  loads. */
    currentPieceArchived?: boolean;
}

const {
    fanfareSlug,
    mode,
    showSetlists,
    aggregated = false,
    readingSetlistId = '',
    readingPos,
    currentPieceArchived,
}: Props = $props();

// The open tab lives in the path, so switching one is a navigation — which is
// what lets the swipe below reuse the prev/next machinery of the detail panes.
const base = $derived(`/fanfare/${page.params.slug}/partitions`);
const tabs: (SectionTab & { value: PartitionView })[] = $derived(
    showSetlists
        ? [
              {
                  value: 'pieces',
                  label: m.setlists_tabPieces(),
                  icon: FileMusic,
                  href: base,
              },
              {
                  value: 'setlists',
                  label: m.setlists_tabSetlists(),
                  icon: ListMusic,
                  href: `${base}/setlists`,
              },
          ]
        : [],
);

const index = $derived(tabs.findIndex((tab) => tab.value === mode));
const previousTab = $derived(index > 0 ? tabs[index - 1] : null);
const nextTab = $derived(
    index >= 0 && index < tabs.length - 1 ? tabs[index + 1] : null,
);

// The gesture commits a whole animation before the route lands, so the bar
// would otherwise keep highlighting the tab that has already slid away.
let committedSide = $state<'previous' | 'next' | null>(null);
const shownValue = $derived(
    (committedSide === 'previous'
        ? previousTab?.value
        : committedSide === 'next'
          ? nextTab?.value
          : null) ?? mode,
);
</script>

{#snippet panel(value: PartitionView, live = true)}
	{#if value === 'pieces'}
		<PieceList
			{aggregated}
			compact={!aggregated}
			fanfareSlug={aggregated ? '' : fanfareSlug}
			currentPieceId={page.params.pieceId}
			{currentPieceArchived}
			ownsSearch={live}
		/>
	{:else}
		<SetlistList
			{aggregated}
			fanfareSlug={aggregated ? '' : fanfareSlug}
			currentSetlistId={page.params.setlistId}
		/>
	{/if}
{/snippet}

{#snippet previousPanel()}
	{#if previousTab}{@render panel(previousTab.value, false)}{/if}
{/snippet}

{#snippet nextPanel()}
	{#if nextTab}{@render panel(nextTab.value, false)}{/if}
{/snippet}

{#if mode === 'reading'}
	<SetlistReadingList {aggregated} {fanfareSlug} setlistId={readingSetlistId} currentPos={readingPos} />
{:else if tabs.length === 0}
	{@render panel(mode)}
{:else}
	<SectionTabs {tabs} current={shownValue} label={m.setlists_view()} />

	<!-- The bar stays put and the list slides under it: the tabs are the frame
	     of the pager, not part of what is being paged. Arrow keys stay with the
	     detail pane, which is on screen next to this one from `expanded` up. -->
	<SwipeContainer
		bleed="list"
		fillWindow
		keyboard={false}
		previousHref={previousTab?.href ?? null}
		nextHref={nextTab?.href ?? null}
		previous={previousTab ? previousPanel : undefined}
		next={nextTab ? nextPanel : undefined}
		bind:committedSide
	>
		{@render panel(mode)}
	</SwipeContainer>
{/if}
