<script lang="ts" generics="T">
import { Check, Search } from '@lucide/svelte';
import { Popover, Portal } from '@skeletonlabs/skeleton-svelte';
import { type Snippet, tick, untrack } from 'svelte';
import { MediaQuery } from 'svelte/reactivity';
import { holdHeight } from '#lib/actions/holdHeight.ts';
import { hasNavRail, TWO_PANES } from '#lib/breakpoints.ts';
import { closeOnBack } from '#lib/close-on-back.svelte.ts';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PendingSpinner from '#lib/components/PendingSpinner.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import * as m from '#lib/paraglide/messages.js';
import { foldText } from '#lib/search.ts';
import type { Edge } from '#lib/sheet-drag.ts';

interface Group {
    label?: string;
    items: T[];
}

interface Props {
    open: boolean;
    /** Sheet heading. */
    title: string;
    /** One line under the heading, for a rule the list cannot state itself. */
    description?: string;
    groups: Group[];
    /** Chosen id, or the chosen ids when `multiple`. */
    value: string | string[];
    /** Pick as many as you like: rows toggle and the sheet stays open. */
    multiple?: boolean;
    itemId: (item: T) => string;
    itemLabel: (item: T) => string;
    /** Text the search matches on; defaults to itemLabel. */
    itemSearch?: (item: T) => string;
    /** Rich rendering of a row; defaults to itemLabel on one line. It also
     *  gets whether the row is chosen. */
    item?: Snippet<[T, boolean]>;
    onpick: (id: string) => void;
    /** Where the sheet is mounted; the body when unset. A sheet opened from a
     *  native `<dialog>` must go inside it: the body sits under the top
     *  layer, so the sheet would open behind the dialog. */
    target?: HTMLElement;
    /** Never offer a search, however long the list: for one whose names are
     *  all known at a glance. */
    noSearch?: boolean;
    /** The search field's placeholder, when the list can be searched by more
     *  than what each row shows first. */
    placeholder?: string;
    /** The edge a phone sheet comes from. See Sheet. */
    edge?: Edge;
    /** Set when the list failed to load: the sheet says so above what it
     *  has, and this tries again. */
    retry?: () => void;
    /** Set while the list loads: the sheet shows placeholder rows instead of
     *  saying there is nothing. */
    loading?: boolean;
    /** What the sheet says when the list is empty before any search. */
    empty?: string;
    /** The button that opens the list. From `expanded` up, the list then
     *  opens as a menu under it rather than as a dialog in the middle of the
     *  screen, as wide as the button. Not for `multiple`, which keeps its
     *  Done button. */
    anchor?: () => HTMLElement | null;
    /** With `multiple`, the rows whose change is on its way to the server.
     *  Their tick turns into a spinner, and a tap on them does nothing. */
    pendingIds?: readonly string[];
}

let {
    open = $bindable(),
    title,
    description,
    groups,
    value,
    multiple = false,
    itemId,
    itemLabel,
    itemSearch,
    item,
    onpick,
    target,
    noSearch = false,
    placeholder = m.common_search(),
    edge,
    retry,
    loading = false,
    empty,
    anchor,
    pendingIds = [],
}: Props = $props();

const twoPanes = new MediaQuery(TWO_PANES);
/** Whether the list opens as a menu under its button: on a wide window, when
 *  the button is on screen. A phone's floating button is hidden there, and
 *  its list keeps the sheet. Decided as the list opens, so a window turned
 *  while it is open does not change its frame. */
let anchored = $state(false);
$effect.pre(() => {
    if (!open) return;
    untrack(() => {
        const button = anchor?.();
        anchored =
            !multiple &&
            twoPanes.current &&
            !!button &&
            button.getClientRects().length > 0;
    });
});

// Below this, a search field is noise: the whole list already fits on screen
// and typing costs more than looking.
const SEARCH_FROM = 8;

let query = $state('');
let searchInput = $state<HTMLInputElement | null>(null);
let list = $state<HTMLDivElement | null>(null);

const chosenIds = $derived(
    // '' is chosen too, when a row stands for none.
    new Set(Array.isArray(value) ? value : [value]),
);
const total = $derived(
    groups.reduce((count, group) => count + group.items.length, 0),
);
const searchable = $derived(!noSearch && total >= SEARCH_FROM);
// A list with a search keeps its height once used. Not under an error banner:
// the banner goes once the list loads again, and would leave its room blank.
const holding = $derived(searchable && !retry);
/** Whether the list shows every row: its height may hold then. */
const unfiltered = () => query === '';

// Groups keep their order and their headings; only their items narrow. An empty
// group always drops out, whether the search emptied it or it arrived that way,
// so no heading ever stands over nothing.
const filtered = $derived.by(() => {
    const needle = foldText(query.trim());
    return groups
        .map((group) => ({
            label: group.label,
            items: needle
                ? group.items.filter((it) =>
                      foldText(itemSearch?.(it) ?? itemLabel(it)).includes(
                          needle,
                      ),
                  )
                : group.items,
        }))
        .filter((group) => group.items.length > 0);
});

// On a compact window the sheet shares the screen with the keyboard, so the
// search field only takes focus where there is room for both; elsewhere focus
// lands on the list, which a screen reader announces and a keyboard can scroll.
const initialFocusEl = () => (searchable && hasNavRail() ? searchInput : list);

/** A menu focuses its chosen row, so the arrows start from there. */
function menuFocusEl(): HTMLElement | null {
    if (searchable) return searchInput;
    return (
        list?.querySelector<HTMLElement>('[aria-current="true"]') ??
        list?.querySelector<HTMLElement>('button') ??
        list
    );
}

/** The menu's least width in pixels. It is as wide as its button otherwise,
 *  as a Material select menu is as wide as its field. Keep in step with the
 *  classes of Popover.Content. */
const MENU_MIN = 256;

/** The menu lines up with the start of its button, as Material menus do, and
 *  with its end when it would not fit on the screen that way. */
const positioning = $derived.by(() => {
    const rect = open ? anchor?.()?.getBoundingClientRect() : undefined;
    const width = rect ? Math.max(rect.width, MENU_MIN) : 0;
    const end = !!rect && rect.left + width > window.innerWidth - 8;
    return {
        placement: end ? ('bottom-end' as const) : ('bottom-start' as const),
        gutter: 4,
        getAnchorElement: () => anchor?.() ?? null,
    };
});

/** In a menu, up and down move between the rows. Down from the search field
 *  goes to the first row, and up from the first row goes back to it. */
function moveFocus(event: KeyboardEvent) {
    const keys = ['ArrowDown', 'ArrowUp', 'Home', 'End'];
    if (!anchored || !list || !keys.includes(event.key)) return;
    const rows = [...list.querySelectorAll<HTMLElement>('button')];
    if (rows.length === 0) return;
    const fromSearch = event.target === searchInput;
    if (fromSearch && event.key !== 'ArrowDown') return;
    const at = rows.indexOf(document.activeElement as HTMLElement);
    event.preventDefault();
    if (event.key === 'ArrowUp' && at === 0 && searchInput) {
        searchInput.focus();
        return;
    }
    let next: number;
    if (event.key === 'Home') next = 0;
    else if (event.key === 'End') next = rows.length - 1;
    else if (fromSearch || at === -1) next = 0;
    else if (event.key === 'ArrowDown')
        next = Math.min(at + 1, rows.length - 1);
    else next = Math.max(at - 1, 0);
    rows[next].focus();
}

// Back closes the menu rather than leaving the page under it, as it closes
// the Sheet.
closeOnBack(
    () => open && anchored,
    () => {
        open = false;
    },
);

// Reopening starts from the whole list: a leftover search would hide rows the
// user never narrowed away.
$effect(() => {
    if (open) query = '';
});

// A long list opens on the chosen row, in the middle of the list, rather than
// on its first rows. Again when the rows arrive after the sheet opened, but not
// on a search or a refresh of the same rows: the list stays where the user put
// it.
let centeredAt: number | null = null;
$effect(() => {
    if (!open) {
        centeredAt = null;
        return;
    }
    // Read here, so the rows arriving run this again.
    void total;
    if (!list || anchored) return;
    const scroller = list;
    tick().then(() => centreChosen(scroller));
});

// A menu's list only gets its height, and so its scrollbar, once the menu is
// placed, a few frames after it opens.
$effect(() => {
    if (!open || !anchored || !list) return;
    const scroller = list;
    const observer = new ResizeObserver(() => centreChosen(scroller));
    observer.observe(scroller);
    return () => observer.disconnect();
});

/** Scroll the list so the chosen row is in its middle, once per opening and
 *  again when the rows arrive. */
function centreChosen(scroller: HTMLElement) {
    if (multiple || total === centeredAt) return;
    const row = scroller.querySelector<HTMLElement>('[aria-current="true"]');
    // A list that does not scroll yet is tried again when it does.
    if (!row || scroller.scrollHeight <= scroller.clientHeight) return;
    centeredAt = total;
    const box = scroller.getBoundingClientRect();
    const rect = row.getBoundingClientRect();
    scroller.scrollTop += rect.top - box.top - (box.height - rect.height) / 2;
}

// A menu builds its rows on its first opening, as the Sheet does.
let built = $state(false);
$effect.pre(() => {
    if (open) built = true;
});

function pick(picked: T) {
    if (pendingIds.includes(itemId(picked))) return;
    if (!multiple) open = false;
    // As a native select: picking the chosen row again changes nothing.
    if (!multiple && itemId(picked) === value) return;
    onpick(itemId(picked));
}
</script>

<!-- Both frames portal out of the band layout and carry the aria-modal and
     data-state pair that $lib/modal.ts matches to suspend swipe and
     pull-to-refresh: the menu is modal for that reason too. With a search,
     both keep their height once used, so they do not jump as the list
     narrows. -->
{#if anchored}
	<Popover
		{open}
		onOpenChange={(details) => { open = details.open; }}
		modal
		initialFocusEl={menuFocusEl}
		finalFocusEl={() => anchor?.() ?? null}
		{positioning}
	>
		<Portal {target}>
			<Popover.Positioner class="z-50">
				<Popover.Content {@attach holdHeight(open, holding, unfiltered)} aria-label={title} class="menu-panel card flex flex-col overflow-hidden w-[max(var(--reference-width),16rem)] max-w-(--available-width) max-h-[min(var(--held-height,28rem),28rem,var(--available-height))] min-h-[min(var(--held-height,0px),28rem,var(--available-height))] border border-surface-200-800 bg-surface-50-950 shadow-lg outline-none">
					{#if description}
						<Popover.Description class="shrink-0 px-4 pt-3 text-xs text-surface-500">{description}</Popover.Description>
					{/if}
					{#if built}
						{@render content()}
					{/if}
				</Popover.Content>
			</Popover.Positioner>
		</Portal>
	</Popover>
{:else}
	<Sheet bind:open {title} {description} {target} {initialFocusEl} {edge} height={holding ? 'tall' : 'auto'} fullList={unfiltered} scroll={false} bleed footer={multiple ? done : undefined}>
		{@render content()}
	</Sheet>
{/if}

{#snippet content()}
	{#if retry}
		<div class="px-4 shrink-0">
			<LoadFailure {retry} compact />
		</div>
	{/if}
	{#if searchable && anchored}
		<!-- In a menu the search is its first row, with no frame of its own: the
		     menu's border is the only one. The line under it thickens on focus,
		     as a Material filled field's active indicator does. -->
		<div class="flex min-h-12 shrink-0 items-center gap-3 border-b border-surface-200-800 px-4 text-surface-500 transition-[border-color,box-shadow] focus-within:border-primary-500 focus-within:shadow-[inset_0_-1px_0_var(--color-primary-500)]">
			<Search size={16} class="shrink-0" />
			{@render searchField()}
		</div>
	{:else if searchable}
		<div class="px-4 pb-1 shrink-0">
			<label class="flex items-center gap-2 rounded-lg border border-surface-200-800 px-3 py-2 pointer-coarse:min-h-12 text-surface-500">
				<Search size={16} class="shrink-0" />
				{@render searchField()}
			</label>
		</div>
	{/if}
	<!-- svelte-ignore a11y_no_noninteractive_element_interactions: the keys move between the rows it holds. -->
	<div bind:this={list} tabindex="-1" role="group" aria-label={title} onkeydown={moveFocus} class="min-h-0 flex-1 overflow-y-auto scrollbar-hint {anchored ? '' : 'pt-2 pb-2'} focus:outline-none">
		{#if loading && total === 0}
			<div class="px-4"><SkeletonList count={3} lines={1} /></div>
		{:else if filtered.length === 0}
			<p class="text-surface-500 text-sm py-8 text-center">{total === 0 && empty ? empty : m.common_noResults()}</p>
		{:else}
			{#each filtered as group, index (group.label ?? index)}
				{#if group.label}
					<p class="px-4 pt-3 pb-1 text-xs font-medium uppercase tracking-wide text-surface-500">{group.label}</p>
				{/if}
				{#each group.items as option (itemId(option))}
					{@const isChosen = chosenIds.has(itemId(option))}
					{@const isPending = pendingIds.includes(itemId(option))}
					<button
						type="button"
						onclick={() => pick(option)}
						aria-busy={isPending || undefined}
						aria-pressed={multiple ? isChosen : undefined}
						aria-current={!multiple && isChosen ? 'true' : undefined}
						class="relative row-press w-full flex items-center gap-3 px-4 {anchored ? 'min-h-12 py-2' : 'py-3'} text-left transition-colors {isChosen ? 'bg-primary-500/10 hover:bg-primary-500/20' : 'hover:bg-surface-200-800'}"
					>
						<span class="min-w-0 flex-1">
							{#if item}
								{@render item(option, isChosen)}
							{:else}
								<span class="block truncate text-sm {isChosen && !multiple ? 'font-semibold' : ''}">{itemLabel(option)}</span>
							{/if}
						</span>
						{#if isChosen || isPending}
							<span class="shrink-0 text-primary-800-200">
								<PendingSpinner pending={isPending} size={16}>
									<Check size={16} class={isChosen ? '' : 'invisible'} />
								</PendingSpinner>
							</span>
						{/if}
					</button>
				{/each}
			{/each}
		{/if}
	</div>
{/snippet}

{#snippet searchField()}
	<input
		bind:this={searchInput}
		bind:value={query}
		type="search"
		{placeholder}
		aria-label={m.common_search()}
		onkeydown={moveFocus}
		class="w-full bg-transparent text-sm text-surface-900-100 focus:outline-none"
	/>
{/snippet}

<!-- Picking one row no longer closes the sheet when several can be picked, so
     something has to say the choice is over. -->
{#snippet done()}
	<button type="button" class="btn preset-filled-primary-500 w-full" onclick={() => { open = false; }}>
		{m.common_done()}
	</button>
{/snippet}
