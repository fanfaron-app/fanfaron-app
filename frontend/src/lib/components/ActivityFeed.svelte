<script lang="ts">
import { Newspaper } from '@lucide/svelte';
import ActivityItem from '#lib/components/ActivityItem.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import InfiniteList from '#lib/components/InfiniteList.svelte';
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { showAnswer } from '#lib/feed-answers.ts';
import { activityListSource } from '#lib/list-sources.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** A band's slug, or the aggregated scope. */
    scope: string;
    showBand?: boolean;
    currentActivityId?: string;
}

let { scope, showBand = true, currentActivityId }: Props = $props();

// biome-ignore lint/suspicious/noExplicitAny: feed entries are polymorphic
type FeedEntry = any;

// Changing the scope (band switch) reloads the feed.
const feed = $derived(activityListSource<FeedEntry>(scope));

// An answer shows on every entry about the event, and in the imminent band
// above the feed: see `showAnswer`.
function setEventStatus(eventId: string, status: string | null) {
    showAnswer(eventId, status);
}
</script>

<InfiniteList queryKey={feed.queryKey} queryFn={feed.queryFn}>
	{#snippet list(items)}
		<ul class="space-y-0.5" role="list">
			{#each items as item (item.id)}
				<li>
					<ActivityItem {item} {showBand} {currentActivityId} onStatusChange={setEventStatus} />
				</li>
			{/each}
		</ul>
	{/snippet}
	{#snippet empty()}
		<EmptyState icon={Newspaper} message={m.activity_empty()} />
	{/snippet}
	<!-- Rows with the markup of the feed, so they are as tall: the icon, two
	     lines of text, then the band and the date. -->
	{#snippet skeleton()}
		<SkeletonRows count={8} class="space-y-0.5" rowClass="flex items-start gap-3 rounded-lg border-2 border-transparent px-3 py-2.5">
			{#snippet row()}
				<span class="w-10 h-10 shrink-0 rounded-full bg-surface-200-800"></span>
				<div class="min-w-0 flex-1">
					<p class="text-sm"><TextBar length={30} /></p>
					<p class="text-sm"><TextBar length={18} /></p>
					<p class="text-xs mt-0.5"><TextBar length={14} /></p>
				</div>
			{/snippet}
		</SkeletonRows>
	{/snippet}
</InfiniteList>
