<script lang="ts">
import { Pencil, Plus } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import PickerField from '#lib/components/PickerField.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import { formatDayRange } from '#lib/format.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    type EventGroupSummary,
    eventGroupsOptions,
} from '#lib/queries/event-groups.ts';

interface Props {
    slug: string;
    /** The group the event is in, or null. */
    value: string | null;
    /** The name of a new group the event will be made with, not saved yet. */
    pendingName?: string | null;
    /** The name a new group starts from: the event's. */
    suggestedName?: string;
    /** An existing group, or null for none, was picked. */
    onpick: (id: string | null) => void;
    /** A new group was named. */
    oncreate: (name: string) => void;
    disabled?: boolean;
    describedby?: string;
    /** Where to edit the chosen group, beside the field. None while no group
     *  is chosen. */
    editHref?: string | null;
}

let {
    slug,
    value,
    pendingName = null,
    suggestedName = '',
    onpick,
    oncreate,
    disabled = false,
    describedby,
    editHref = null,
}: Props = $props();

interface Choice {
    id: string;
    name: string;
    detail: string;
}

const NONE = 'none';
const NEW = 'new';

const groupsQuery = createQuery(() => eventGroupsOptions(slug));

/** "Feb 13 → Feb 14, 2027", or one day. An all-day bound is a day. */
function dates(group: EventGroupSummary): string {
    return formatDayRange(
        { iso: group.start_date, allDay: group.starts_all_day },
        { iso: group.end_date, allDay: group.ends_all_day },
        { day: 'numeric', month: 'short', year: 'numeric' },
    );
}

/** A group as the sheet lists it. */
function choice(group: EventGroupSummary): Choice {
    return {
        id: group.id,
        name: group.name,
        detail: `${m.eventGroups_count({ count: group.event_count })} · ${dates(group)}`,
    };
}

// The groups still to come first, the closest first; then the past ones,
// the latest first, as the server sends them.
const choices = $derived.by(() => {
    const now = Date.now();
    const all = groupsQuery.data ?? [];
    const coming = all
        .filter((group) => new Date(group.ends_at).getTime() >= now)
        .sort((a, b) => a.start_date.localeCompare(b.start_date));
    const past = all.filter((group) => new Date(group.ends_at).getTime() < now);
    return [
        { items: [{ id: NONE, name: m.eventGroups_none(), detail: '' }] },
        { label: m.eventGroups_upcoming(), items: coming.map(choice) },
        { label: m.eventGroups_past(), items: past.map(choice) },
        {
            items: [
                {
                    id: NEW,
                    name: pendingName ?? m.eventGroups_new(),
                    detail: '',
                },
            ],
        },
    ];
});

const shown = $derived(pendingName ? NEW : (value ?? NONE));

let naming = $state(false);
let draft = $state('');
let nameInput: HTMLInputElement | undefined = $state();

/** A choice of the sheet: a group, none, or a new one to name. */
function pick(id: string) {
    if (id === NEW) {
        draft = pendingName ?? suggestedName.trim();
        naming = true;
        return;
    }
    onpick(id === NONE ? null : id);
}

/** Make the new group under the name typed. */
function create(event: SubmitEvent) {
    event.preventDefault();
    const name = draft.trim();
    if (!name) return;
    naming = false;
    oncreate(name);
}
</script>

<div class="space-y-1">
	{#snippet editLink()}
		<a href={editHref} aria-label={m.eventGroups_edit()} title={m.eventGroups_edit()} class="btn-icon size-12 shrink-0 hover:preset-tonal">
			<Pencil size={20} aria-hidden="true" />
		</a>
	{/snippet}
	<PickerField
		label={m.eventGroups_field()}
		title={m.eventGroups_field()}
		groups={choices}
		value={shown}
		itemId={(item) => item.id}
		itemLabel={(item) => item.name}
		itemSearch={(item) => item.id === NONE || item.id === NEW ? '' : item.name}
		onpick={pick}
		{disabled}
		{describedby}
		trailing={editHref ? editLink : undefined}
	>
		{#snippet item(group)}
			{#if group.id === NEW && !pendingName}
				<span class="flex items-center gap-2 font-semibold text-primary-700-300">
					<Plus size={16} aria-hidden="true" />
					{group.name}
				</span>
			{:else}
				<span class="block">{group.name}</span>
				{#if group.detail}
					<span class="block text-sm text-surface-600-400">{group.detail}</span>
				{/if}
			{/if}
		{/snippet}
	</PickerField>
	<p class="text-xs text-surface-600-400">{m.eventGroups_help()}</p>
</div>

<Sheet bind:open={naming} title={m.eventGroups_newTitle()} initialFocusEl={() => nameInput ?? null}>
	<form class="space-y-3" onsubmit={create}>
		<label class="block space-y-1">
			<span class="field-label">{m.eventGroups_name()}</span>
			<input bind:this={nameInput} bind:value={draft} class="input" maxlength="200" required />
		</label>
		<p class="text-xs text-surface-600-400">{m.eventGroups_newHelp()}</p>
		<button type="submit" class="btn w-full preset-filled-primary-500" disabled={!draft.trim()}>
			{m.eventGroups_create()}
		</button>
	</form>
</Sheet>
