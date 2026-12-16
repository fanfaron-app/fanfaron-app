<script lang="ts">
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { tick } from 'svelte';
import Sheet from '#lib/components/Sheet.svelte';
import { activeFilterCount, EVENT_STATUSES } from '#lib/event-filters.ts';
import * as m from '#lib/paraglide/messages.js';

interface EventType {
    id: string;
    name: string;
}

interface Props {
    statuses: string[];
    onStatusesChange: (s: string[]) => void;
    eventTypes: EventType[];
    selectedTypeIds: string[];
    onTypeIdsChange: (ids: string[]) => void;
    /** Whether the list shows the clashes with the other bands. */
    showConflicts?: boolean;
    /** Show or hide the clashes. No switch without it. */
    onShowConflictsChange?: (shown: boolean) => void;
    /** Back to the default filters. No button without it. */
    onReset?: () => void;
    /** Whether the sheet is open. */
    open?: boolean;
    /** The edge a phone sheet comes from: the top when a header action opens
     *  it. */
    edge?: 'top' | 'bottom';
    /** Runs when the sheet closes. */
    onclose?: () => void;
}

let {
    statuses,
    onStatusesChange,
    eventTypes,
    selectedTypeIds,
    onTypeIdsChange,
    showConflicts = true,
    onShowConflictsChange,
    onReset,
    open = $bindable(false),
    edge = 'bottom',
    onclose,
}: Props = $props();

let statusGroup: HTMLFieldSetElement | undefined = $state();

/** Back to the defaults. The button then goes away, so the focus moves to the
 *  first filter rather than falling out of the sheet. */
async function reset() {
    onReset?.();
    await tick();
    statusGroup
        ?.querySelector<HTMLInputElement>('input:not(:disabled)')
        ?.focus();
}

const STATUS_LABELS: Record<string, () => string> = {
    PENDING: m.events_toConfirm,
    CONFIRMED: m.events_confirmed,
    CANCELLED: m.events_cancelled,
};

function toggleStatus(value: string) {
    const active = statuses.includes(value);
    if (active && statuses.length <= 1) return;
    onStatusesChange(
        active ? statuses.filter((s) => s !== value) : [...statuses, value],
    );
}

function toggleType(id: string) {
    const active = selectedTypeIds.includes(id);
    if (active && selectedTypeIds.length <= 1) return;
    onTypeIdsChange(
        active
            ? selectedTypeIds.filter((t) => t !== id)
            : [...selectedTypeIds, id],
    );
}

const count = $derived(activeFilterCount(statuses, selectedTypeIds));
</script>

{#snippet resetButton()}
	<button
		type="button"
		class="btn w-full text-primary-800-200 hover:preset-tonal"
		disabled={count === 0}
		onclick={reset}
	>
		{m.events_resetFilters()}
	</button>
{/snippet}

<!-- The rows run to the sheet's edges, so each checkbox row is a full-width
     target. A status or type cannot be the last one left out. The reset button
     stays when there is nothing to reset, so the sheet keeps its height. The
     clashes switch is not a filter: it does not count, and reset leaves it. -->
<Sheet
	bind:open
	title={m.events_filters()}
	{edge}
	{onclose}
	width="sm"
	bleed
	footer={onReset ? resetButton : undefined}
>
	<fieldset bind:this={statusGroup} class="py-1">
		<legend class="px-4 pt-2 pb-1 text-xs font-semibold text-surface-600-400">
			{m.events_statusFilter()}
		</legend>
		{#each EVENT_STATUSES as value (value)}
			<label class="flex min-h-12 items-center gap-3 px-4 text-sm cursor-pointer hover:bg-surface-100-900">
				<input
					type="checkbox"
					class="checkbox"
					checked={statuses.includes(value)}
					disabled={statuses.includes(value) && statuses.length <= 1}
					onchange={() => toggleStatus(value)}
				/>
				<span>{STATUS_LABELS[value]()}</span>
			</label>
		{/each}
	</fieldset>
	{#if eventTypes.length > 0}
		<hr class="border-surface-200-800" />
		<fieldset class="py-1">
			<legend class="px-4 pt-3 pb-1 text-xs font-semibold text-surface-600-400">
				{m.events_eventTypeFilter()}
			</legend>
			{#each eventTypes as et (et.id)}
				<label class="flex min-h-12 items-center gap-3 px-4 text-sm cursor-pointer hover:bg-surface-100-900">
					<input
						type="checkbox"
						class="checkbox"
						checked={selectedTypeIds.includes(et.id)}
						disabled={selectedTypeIds.includes(et.id) && selectedTypeIds.length <= 1}
						onchange={() => toggleType(et.id)}
					/>
					<span>{et.name}</span>
				</label>
			{/each}
		</fieldset>
	{/if}
	{#if onShowConflictsChange}
		<hr class="border-surface-200-800" />
		<Switch
			checked={showConflicts}
			onCheckedChange={(e) => onShowConflictsChange(e.checked)}
			class="flex min-h-12 items-center justify-between gap-3 px-4 cursor-pointer hover:bg-surface-100-900"
		>
			<Switch.Label class="text-sm">{m.events_showConflicts()}</Switch.Label>
			<Switch.Control>
				<Switch.Thumb />
			</Switch.Control>
			<Switch.HiddenInput />
		</Switch>
	{/if}
</Sheet>
