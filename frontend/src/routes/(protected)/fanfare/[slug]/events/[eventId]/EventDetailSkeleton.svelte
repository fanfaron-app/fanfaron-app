<script lang="ts">
import { CalendarDays, MapPin } from '@lucide/svelte';
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { type EventDates, eventWhenLines } from '#lib/eventDates.ts';

interface Props {
    /** What the list row knew of the event, when a cached list had it. */
    seed?: (EventDates & { location: string | null }) | undefined;
}

const { seed }: Props = $props();

const when = $derived(seed ? eventWhenLines(seed) : null);

const ROW = 'flex min-h-14 items-center gap-4 px-3 py-1';
</script>

<!-- The event page while it loads: its rows in the same places, with what the
     list row already knew (the day, the place) and skeletons for the rest. -->
{#snippet row()}
	<span class="size-6 shrink-0 rounded-full bg-surface-200-800"></span>
	<span class="min-w-0 flex-1">
		<span class="block"><TextBar length={20} /></span>
		<span class="block text-sm"><TextBar length={12} /></span>
	</span>
{/snippet}

<section class="space-y-6" aria-busy="true">
	<div class="-mx-3">
		<!-- The status. -->
		<SkeletonRows count={1} rowClass={ROW} {row} />
		{#if seed && when}
			<div class={ROW}>
				<CalendarDays size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
				<span class="min-w-0 flex-1">
					<span class="block">{when.day}</span>
					{#if when.detail}
						<span class="block text-sm text-surface-600-400">{when.detail}</span>
					{/if}
				</span>
			</div>
			{#if seed.location}
				<div class={ROW}>
					<MapPin size={24} class="shrink-0 text-surface-600-400" aria-hidden="true" />
					<span class="min-w-0 flex-1">{seed.location}</span>
				</div>
			{/if}
		{:else}
			<SkeletonRows count={2} rowClass={ROW} {row} />
		{/if}
		<!-- The organizers and who is coming. -->
		<SkeletonRows count={2} rowClass={ROW} {row} />
	</div>
	<!-- My answer. -->
	<div class="skeleton-delayed" aria-hidden="true">
		<div class="space-y-3 animate-pulse motion-reduce:animate-none">
			<p class="font-semibold"><TextBar length={14} /></p>
			<div class="h-14 rounded-xl bg-surface-200-800"></div>
		</div>
	</div>
</section>
