<script lang="ts">
import PickerField from '#lib/components/PickerField.svelte';
import { splitEventsForPicker } from '#lib/eventPicker.ts';
import { eventTypeLabel, groupedLabel } from '#lib/eventTypes.ts';
import { NO_EVENT } from '#lib/expenses.ts';
import { formatDay } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';

export interface PickableEvent {
    id: string;
    name: string | null;
    event_type: string | null;
    location: string | null;
    start_date: string;
    all_day?: boolean;
    group?: { name: string } | null;
}

interface Props {
    events: PickableEvent[];
    value: string;
    onpick: (id: string) => void;
    invalid?: boolean;
    /** Offer "No event" first, picked as `NO_EVENT`. */
    allowNone?: boolean;
}

let {
    events,
    value,
    onpick,
    invalid = false,
    allowNone = false,
}: Props = $props();

// The choice of no event, as a row of the sheet.
const noEvent: PickableEvent = {
    id: NO_EVENT,
    name: m.expenses_noEvent(),
    event_type: null,
    location: null,
    start_date: '',
};

// Past first: a claim almost always follows an event that already happened.
// "No event" comes before both, in a group of its own with no heading.
const groups = $derived.by(() => {
    const { past, upcoming } = splitEventsForPicker(events);
    return [
        { items: allowNone ? [noEvent] : [] },
        { label: m.events_headingPast(), items: past },
        { label: m.events_headingUpcoming(), items: upcoming },
    ].filter((group) => group.items.length > 0);
});

function label(event: PickableEvent): string {
    if (event.id === NO_EVENT) return m.expenses_noEvent();
    return `${groupedLabel(event)} · ${formatDay(event.start_date, event.all_day)}`;
}

// A rehearsal is named after its type and half of them share a venue, so the
// search has to reach past the title or the narrowing is useless.
function searchText(event: PickableEvent): string {
    if (event.id === NO_EVENT) return m.expenses_noEvent();
    return [
        groupedLabel(event),
        eventTypeLabel(event.event_type),
        event.location ?? '',
        formatDay(event.start_date, event.all_day),
    ].join(' ');
}

function subtitle(event: PickableEvent): string {
    return [eventTypeLabel(event.event_type), event.location]
        .filter(Boolean)
        .join(' · ');
}
</script>

<PickerField
	label={m.expenses_event()}
	title={m.expenses_eventTitle()}
	{groups}
	{value}
	{invalid}
	{onpick}
	placeholder={m.expenses_eventPlaceholder()}
	itemId={(event) => event.id}
	itemLabel={label}
	itemSearch={searchText}
>
	{#snippet item(event)}
		{#if event.id === NO_EVENT}
			<span class="block truncate text-sm font-medium">{m.expenses_noEvent()}</span>
		{:else}
		<span class="flex items-baseline justify-between gap-3">
			<span class="truncate text-sm font-medium">{groupedLabel(event)}</span>
			<span class="shrink-0 text-xs text-surface-500">{formatDay(event.start_date, event.all_day)}</span>
		</span>
		{#if subtitle(event)}
			<span class="block truncate text-xs text-surface-500">{subtitle(event)}</span>
		{/if}
		{/if}
	{/snippet}
</PickerField>
