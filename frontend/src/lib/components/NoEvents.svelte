<script lang="ts">
import { CalendarDays } from '@lucide/svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import { filtersHideEvents } from '#lib/event-filters.ts';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    /** The whole agenda, or one side of today when only it is empty. */
    side: 'all' | 'upcoming' | 'ended';
    statuses: string[];
    typeIds: string[];
    /** Whether the page may show the drafts, which the default filters of
     *  the board hold. */
    board?: boolean;
    /** Bring back the default filters. Offered when the filters hide events. */
    onResetFilters?: () => void;
}

const {
    side,
    statuses,
    typeIds,
    board = false,
    onResetFilters,
}: Props = $props();

const filtered = $derived(filtersHideEvents(statuses, typeIds, board));
const message = $derived.by(() => {
    if (side === 'upcoming') {
        return filtered ? m.events_noUpcomingFiltered() : m.events_noUpcoming();
    }
    if (side === 'ended') {
        return filtered ? m.events_noPastFiltered() : m.events_noPast();
    }
    return filtered ? m.events_noneFiltered() : m.events_none();
});
</script>

<!-- The empty agenda and the empty table. When the filters may be what hides
     the events, it says so and offers to reset them. One side of today only
     says so in a line, under or above the Today mark. -->
{#if side === 'all'}
	<EmptyState icon={CalendarDays} {message}>
		{#if filtered && onResetFilters}
			<button type="button" class="btn preset-tonal" onclick={onResetFilters}>
				{m.events_resetFilters()}
			</button>
		{/if}
	</EmptyState>
{:else}
	<div class="flex flex-col items-center gap-2 px-4 py-3 text-center text-sm text-surface-700-300">
		<p>{message}</p>
		{#if filtered && onResetFilters}
			<button type="button" class="btn btn-sm preset-tonal" onclick={onResetFilters}>
				{m.events_resetFilters()}
			</button>
		{/if}
	</div>
{/if}
