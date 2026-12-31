<script lang="ts" generics="T">
import { ChevronDown, Plus } from '@lucide/svelte';
import type { Snippet } from 'svelte';
import PickerSheet from '#lib/components/PickerSheet.svelte';
import * as m from '#lib/paraglide/messages.js';

interface Group {
    label?: string;
    items: T[];
}

interface Props {
    /** Field label, shown above the trigger and read with the chosen value. */
    label: string;
    /** Sheet heading. On a wide window the list opens as a menu under the
     *  field instead, and this only names it for screen readers. */
    title: string;
    groups: Group[];
    /** Chosen id, or the chosen ids when `multiple`. */
    value: string | string[];
    /** Trigger text while nothing is chosen. Single choice only. */
    placeholder?: string;
    /** Several can be chosen. The field is then the chosen items as chips and
     *  an Add button, not a field that looks like a dropdown menu: the button
     *  opens the same sheet. */
    multiple?: boolean;
    /** How a chosen item shows as a chip, when `multiple`. Its label alone,
     *  when left out. */
    chip?: Snippet<[T]>;
    itemId: (item: T) => string;
    itemLabel: (item: T) => string;
    /** Text the search matches on; defaults to itemLabel. */
    itemSearch?: (item: T) => string;
    /** Rich rendering of a row; defaults to itemLabel on one line. */
    item?: Snippet<[T]>;
    onpick: (id: string) => void;
    invalid?: boolean;
    /** The field cannot be opened, such as while the last choice saves. */
    disabled?: boolean;
    /** The id of what describes the field, such as its saving state. */
    describedby?: string;
    /** No search in the sheet, however long the list: for answers read at a
     *  glance, such as sizes. */
    noSearch?: boolean;
    /** An icon button beside the field, such as one that opens the chosen
     *  item. Single choice only. */
    trailing?: Snippet;
}

let {
    label,
    title,
    groups,
    value,
    placeholder = '',
    multiple = false,
    itemId,
    itemLabel,
    itemSearch,
    item,
    chip,
    onpick,
    invalid = false,
    disabled = false,
    describedby,
    noSearch = false,
    trailing,
}: Props = $props();

const uid = $props.id();
const labelId = `${uid}-label`;
const valueId = `${uid}-value`;
const addId = `${uid}-add`;

let open = $state(false);
let trigger = $state<HTMLButtonElement | null>(null);

/** Up and down open the list too, as on a native select. */
function openOnArrow(event: KeyboardEvent) {
    if (event.key !== 'ArrowDown' && event.key !== 'ArrowUp') return;
    event.preventDefault();
    open = true;
}

const items = $derived(groups.flatMap((group) => group.items));
const chosen = $derived(
    multiple ? null : (items.find((it) => itemId(it) === value) ?? null),
);
// In the order they were chosen.
const chosenItems = $derived(
    multiple && Array.isArray(value)
        ? value
              .map((id) => items.find((it) => itemId(it) === id))
              .filter((it) => it !== undefined)
        : [],
);
</script>

{#if multiple}
	<div class="space-y-1">
		<span id={labelId} class="field-label block">{label}</span>
		<div role="group" aria-labelledby={labelId} class="flex flex-wrap items-center gap-2 pointer-coarse:gap-y-4">
			{#each chosenItems as option (itemId(option))}
				{#if chip}
					{@render chip(option)}
				{:else}
					<span class="inline-flex h-8 items-center rounded-full preset-filled-primary-500 px-3 text-sm">{itemLabel(option)}</span>
				{/if}
			{/each}
			<!-- Read as "Add" then the field's label: the word on the button
			     comes first, so a voice command that says it still finds it. -->
			<button
				type="button"
				aria-haspopup="dialog"
				aria-expanded={open}
				aria-labelledby="{addId} {labelId}"
				aria-describedby={describedby}
				{disabled}
				onclick={() => { open = true; }}
				class="relative touch-target inline-flex h-8 items-center gap-1 rounded-full border pl-2 pr-3 text-sm hover:preset-tonal {invalid ? 'border-error-500' : 'border-surface-300-700'}"
			>
				<Plus size={16} />
				<span id={addId}>{m.common_add()}</span>
			</button>
		</div>
	</div>
{:else}
<div class="space-y-1">
	<span id={labelId} class="field-label block">{label}</span>
	<div class="flex items-center gap-2">
	<button
		bind:this={trigger}
		type="button"
		aria-haspopup="dialog"
		aria-expanded={open}
		aria-labelledby="{labelId} {valueId}"
		aria-describedby={describedby}
		{disabled}
		onclick={() => { open = true; }}
		onkeydown={openOnArrow}
		class="input min-w-0 flex-1 flex items-center justify-between gap-2 text-left press-instant transition-colors disabled:opacity-50 {invalid ? 'border-error-500' : ''}"
	>
		<span id={valueId} class="truncate {chosen ? '' : 'text-surface-500'}">
			{chosen ? itemLabel(chosen) : placeholder}
		</span>
		<ChevronDown size={16} class="shrink-0 text-surface-400" />
	</button>
	{@render trailing?.()}
	</div>
</div>
{/if}

<PickerSheet
	bind:open
	{title}
	{groups}
	{value}
	{multiple}
	{itemId}
	{itemLabel}
	{itemSearch}
	{item}
	{onpick}
	{noSearch}
	anchor={multiple ? undefined : () => trigger}
/>
