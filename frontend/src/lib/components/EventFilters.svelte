<script lang="ts">
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { tick } from 'svelte';
import Sheet from '#lib/components/Sheet.svelte';
import { activeFilterCount, statusChoices } from '#lib/event-filters.ts';
import * as m from '#lib/paraglide/messages.js';

interface EventType {
    id: string;
    name: string;
}

interface Props {
    statuses: string[];
    onStatusesChange: (s: string[]) => void;
    /** Offer the drafts and the deleted events, which only the board sees. */
    board?: boolean;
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
    board = false,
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

/** The first filter that can change. */
function firstFilter(): HTMLInputElement | null {
    return statusGroup?.querySelector('input:not(:disabled)') ?? null;
}

/** Back to the defaults. The button is then disabled, so the focus moves to
 *  the first filter rather than falling out of the sheet. */
async function reset() {
    onReset?.();
    await tick();
    firstFilter()?.focus();
}

const STATUS_LABELS: Record<string, () => string> = {
    PENDING: m.events_toConfirm,
    CONFIRMED: m.events_confirmed,
    CANCELLED: m.events_cancelled,
    DRAFT: m.events_draft,
    DELETED: m.events_deleted,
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

const count = $derived(activeFilterCount(statuses, selectedTypeIds, board));
</script>

{#snippet resetButton()}
	<!-- The negative margins keep the title's line at its height, and line the
	     label up with the switch below. -->
	<button
		type="button"
		class="btn relative touch-target -my-3 -mr-3 text-primary-800-200 hover:preset-tonal"
		aria-label={m.events_resetFilters()}
		disabled={count === 0}
		onclick={reset}
	>
		{m.events_reset()}
	</button>
{/snippet}

<!-- Two columns, so the sheet fits a phone without scrolling. They run to its
     edges, so each checkbox is a target of half its width. A status or type
     cannot be the last one left out. The clashes switch is not a filter: it
     does not count, and reset leaves it. The focus starts on a filter, not on
     the reset button. -->
<Sheet
	bind:open
	title={m.events_filters()}
	{edge}
	{onclose}
	width="sm"
	bleed
	action={onReset ? resetButton : undefined}
	initialFocusEl={firstFilter}
>
	<fieldset bind:this={statusGroup} class="py-1">
		<legend class="px-4 pt-2 pb-1 text-xs font-semibold text-surface-600-400">
			{m.events_statusFilter()}
		</legend>
		<div class="grid grid-cols-2">
			{#each statusChoices(board) as value (value)}
				<label class="flex min-h-12 items-center gap-3 px-4 text-sm leading-tight cursor-pointer hover:bg-surface-100-900">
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
		</div>
	</fieldset>
	{#if eventTypes.length > 0}
		<hr class="border-surface-200-800" />
		<fieldset class="py-1">
			<legend class="px-4 pt-3 pb-1 text-xs font-semibold text-surface-600-400">
				{m.events_eventTypeFilter()}
			</legend>
			<div class="grid grid-cols-2">
				{#each eventTypes as et (et.id)}
					<label class="flex min-h-12 items-center gap-3 px-4 text-sm leading-tight cursor-pointer hover:bg-surface-100-900">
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
			</div>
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
