<script lang="ts" module>
export type ExpenseView = 'musician' | 'event';
</script>

<script lang="ts">
import { CalendarDays, Users } from '@lucide/svelte';
import { page } from '$app/state';
import ExpenseEventDirectory from '#lib/components/ExpenseEventDirectory.svelte';
import ExpenseList from '#lib/components/ExpenseList.svelte';
import ExpenseMusicianDirectory from '#lib/components/ExpenseMusicianDirectory.svelte';
import SectionTabs, { type SectionTab } from '#lib/components/SectionTabs.svelte';
import SwipeContainer from '#lib/components/SwipeContainer.svelte';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    fanfareSlug: string;
    isBoard: boolean;
    currentExpenseId?: string;
    /** Aggregated "all bands" mode: children hit the /api/auth pivots and link
     *  drill-downs within the "all" scope. isBoard = board in ≥1 fanfare. */
    aggregated?: boolean;
}

const { fanfareSlug, isBoard, currentExpenseId, aggregated = false }: Props =
    $props();

const base = $derived(`/fanfare/${page.params.slug}/expenses`);

// The active tab lives in the path (…/by-musician, …/by-event). A single claim
// or the new form has no tab in its path, so it carries the originating tab as
// ?view to keep the master on the right tab beside the detail. Reaching one
// without saying where from shows the directory the section root redirects to.
const view = $derived.by<ExpenseView>(() => {
    const path = page.url.pathname;
    if (path.includes('/expenses/by-musician')) return 'musician';
    if (path.includes('/expenses/by-event')) return 'event';
    return page.url.searchParams.get('view') === 'event' ? 'event' : 'musician';
});

const tabs: (SectionTab & { value: ExpenseView })[] = $derived([
    {
        value: 'musician',
        label: m.expenses_byMusician(),
        icon: Users,
        href: `${base}/by-musician`,
    },
    {
        value: 'event',
        label: m.expenses_byEvent(),
        icon: CalendarDays,
        href: `${base}/by-event`,
    },
]);

const index = $derived(tabs.findIndex((t) => t.value === view));
const previousTab = $derived(index > 0 ? tabs[index - 1] : null);
const nextTab = $derived(index < tabs.length - 1 ? tabs[index + 1] : null);

// The gesture commits a whole animation before the route lands, so the bar
// would otherwise keep highlighting the tab that has already slid away.
let committedSide = $state<'previous' | 'next' | null>(null);
const shownView = $derived(
    (committedSide === 'previous'
        ? previousTab?.value
        : committedSide === 'next'
          ? nextTab?.value
          : null) ?? view,
);
</script>

{#snippet panel(value: ExpenseView)}
	{#if value === 'musician'}
		<ExpenseMusicianDirectory {fanfareSlug} {aggregated} currentMusicianId={page.params.musicianId ?? page.url.searchParams.get('musician') ?? undefined} />
	{:else}
		<ExpenseEventDirectory {fanfareSlug} {aggregated} currentEventId={page.params.eventId} />
	{/if}
{/snippet}

{#snippet previousPanel()}
	{#if previousTab}{@render panel(previousTab.value)}{/if}
{/snippet}

{#snippet nextPanel()}
	{#if nextTab}{@render panel(nextTab.value)}{/if}
{/snippet}

{#if isBoard}
	<SectionTabs {tabs} current={shownView} label={m.expenses_heading()} />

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
		{@render panel(view)}
	</SwipeContainer>
{:else}
	<ExpenseList {fanfareSlug} {isBoard} {aggregated} compact {currentExpenseId} />
{/if}
