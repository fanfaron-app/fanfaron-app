<script lang="ts" module>
import type { LucideIcon } from '@lucide/svelte';

export interface SegmentedOption<T extends string = string> {
    value: T;
    label: string;
    icon?: LucideIcon;
    disabled?: boolean;
}
</script>

<script lang="ts" generics="T extends string">
import { tick } from 'svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import { arrowTarget, tabStop } from '#lib/radio-group.ts';

interface Props {
    options: SegmentedOption<T>[];
    value: T | null;
    onchange: (value: T) => void;
    /** Names the group for screen readers. */
    label?: string;
    /** Id of a visible element that names the group, instead of `label`. */
    labelledby?: string;
    /** Icons only, their label in a tooltip: a compact control in a toolbar.
     *  Otherwise the options share the full width and show their label. */
    iconOnly?: boolean;
    /** Icons and labels at their own width rather than the full width: for a
     *  header with room to spare. */
    compact?: boolean;
    /** The arrow keys move the focus and Space or Enter chooses, instead of
     *  the arrows choosing at once. For a choice the server acts on, such as
     *  a role: an arrow meant to scroll must not change it. */
    manual?: boolean;
    /** Choosing the chosen option again clears the choice, for an answer
     *  that may stay empty. The segments are then toggle buttons, each with
     *  its own tab stop, not radios: a radio cannot be unchecked. */
    onclear?: () => void;
}

const {
    options,
    value,
    onchange,
    label,
    labelledby,
    iconOnly = false,
    compact = false,
    manual = false,
    onclear,
}: Props = $props();

let container: HTMLElement | undefined = $state();
// The option that holds the tab stop while the arrows move the focus without
// choosing (manual mode). Null once the focus leaves or a choice lands.
let roving = $state<number | null>(null);

const current = $derived(options.findIndex((o) => o.value === value));
const isDisabled = (index: number) => !!options[index]?.disabled;
const stop = $derived(roving ?? tabStop(current, options.length, isDisabled));

$effect(() => {
    // A choice that landed takes the tab stop back to the selected option.
    void current;
    roving = null;
});

function focusOption(index: number) {
    container?.querySelectorAll('button')[index]?.focus();
}

/** The arrow keys move along the options. Automatic mode chooses the option
 *  and moves the focus only once the choice is taken: a caller that refuses
 *  it (offline) keeps the focus on the selected option. */
async function onkeydown(event: KeyboardEvent) {
    const from = roving ?? current;
    const index = arrowTarget(event.key, from, options.length, isDisabled);
    if (index === null) return;
    event.preventDefault();
    if (manual) {
        roving = index;
        focusOption(index);
        return;
    }
    onchange(options[index].value);
    await tick();
    if (value === options[index].value) focusOption(index);
}

function onfocusout(event: FocusEvent) {
    if (!container?.contains(event.relatedTarget as Node | null)) roving = null;
}
</script>

{#snippet segment(option: SegmentedOption<T>, index: number, attrs: Record<string, unknown>)}
	<button
		{...attrs}
		type="button"
		role={onclear ? undefined : 'radio'}
		aria-checked={onclear ? undefined : value === option.value}
		aria-pressed={onclear ? value === option.value : undefined}
		aria-label={iconOnly ? option.label : undefined}
		tabindex={onclear || index === stop ? 0 : -1}
		disabled={option.disabled}
		onkeydown={onclear ? undefined : onkeydown}
		onclick={() => {
			if (onclear && value === option.value) onclear();
			else onchange(option.value);
		}}
		class="relative flex items-center justify-center gap-1.5 border text-sm transition-colors disabled:opacity-50 {iconOnly ? 'p-2 pointer-coarse:size-12' : compact ? 'touch-target h-10 px-4 font-medium' : 'touch-target flex-1 h-10 px-2 font-medium'} {index === 0 ? 'rounded-l-lg' : 'border-l-0'} {index === options.length - 1 ? 'rounded-r-lg' : ''} {value === option.value ? 'bg-surface-200-800 border-surface-300-700' : `border-surface-200-800 enabled:hover:bg-surface-100-900 ${iconOnly ? 'text-surface-400' : 'text-surface-600-400'}`}"
	>
		{#if option.icon}<option.icon size={iconOnly ? 18 : 16} aria-hidden="true" />{/if}
		{#if !iconOnly}{option.label}{/if}
	</button>
{/snippet}

<!--
	One choice among a few, drawn as MD3 segmented buttons, the same as the
	section tabs. A radio group (WAI-ARIA APG): one tab stop, the arrow keys move
	along the options. With `onclear`, a group of toggle buttons instead. For a
	switch between pages, use SectionTabs, made of links.
-->
<div
	bind:this={container}
	role={onclear ? 'group' : 'radiogroup'}
	aria-label={labelledby ? undefined : label}
	aria-labelledby={labelledby}
	class="flex {iconOnly || compact ? '' : 'w-full'}"
	{onfocusout}
>
	{#each options as option, index (option.value)}
		{#if iconOnly}
			<Tooltip label={option.label}>
				{#snippet trigger(attrs)}
					{@render segment(option, index, attrs)}
				{/snippet}
			</Tooltip>
		{:else}
			{@render segment(option, index, {})}
		{/if}
	{/each}
</div>
