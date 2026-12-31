<script lang="ts">
import { Check, Plus, Search } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import { SvelteSet } from 'svelte/reactivity';
import { hasNavRail } from '#lib/breakpoints.ts';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import PendingSpinner, {
    PENDING_DELAY_MS,
} from '#lib/components/PendingSpinner.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import * as m from '#lib/paraglide/messages.js';
import { pieceIndexOptions } from '#lib/queries/pieces.ts';
import type { SetlistItem } from '#lib/queries/setlists.ts';
import { foldText } from '#lib/search.ts';
import { coarsePointer } from '#lib/stores/device.ts';

// The sheet that adds tunes to a setlist. A tune may appear more than once in
// a setlist, so a row is not a tick: each tap adds the piece at the end, and
// the row shows where it already is. The page saves as it goes, so each tap
// saves too, and the last one can be taken back.

interface Props {
    open: boolean;
    slug: string;
    /** The setlist's name, for the heading. */
    name: string;
    /** The setlist's tunes, in order. */
    items: SetlistItem[];
    /** Add a piece at the end of the setlist. Resolves to the tune added, or
     *  null when it was not. */
    add: (pieceId: string) => Promise<SetlistItem | null>;
    /** Take a tune back out. Resolves to whether it went. */
    remove: (itemId: string) => Promise<boolean>;
}

let { open = $bindable(), slug, name, items, add, remove }: Props = $props();

// Every piece, the archived ones included: the chip then filters here,
// without a second request. The same pages are cached for the reader and
// kept offline.
const library = createQuery(() => ({
    ...pieceIndexOptions(slug, 'all'),
    enabled: open,
}));

let query = $state('');
let includeArchived = $state(false);
/** The last tune added, while it can be taken back. */
let lastAdded = $state<{ item: SetlistItem; number: number } | null>(null);
/** What the footer says about the last tap. */
let status = $state('');
let searchInput = $state<HTMLInputElement | null>(null);
let list = $state<HTMLDivElement | null>(null);

// Each opening starts afresh: the whole library, nothing to take back.
$effect(() => {
    if (!open) return;
    query = '';
    includeArchived = false;
    lastAdded = null;
    status = '';
});

const pieces = $derived(library.data ?? []);
const hasArchived = $derived(pieces.some((p) => !p.is_active));

const shown = $derived.by(() => {
    const needle = foldText(query.trim());
    // As in the library, a search looks through the archived pieces too, so a
    // piece nobody plays any more is never taken for deleted.
    return pieces.filter(
        (p) =>
            (includeArchived || p.is_active || needle) &&
            (!needle ||
                foldText(`${p.title} ${p.composer ?? ''}`).includes(needle)),
    );
});

/** The numbers each piece already has in the setlist, from 1. */
const numbers = $derived.by(() => {
    const byPiece = new Map<string, number[]>();
    items.forEach((item, index) => {
        const list = byPiece.get(item.piece_id) ?? [];
        list.push(index + 1);
        byPiece.set(item.piece_id, list);
    });
    return byPiece;
});

// On a phone the keyboard would hide half the sheet, so the search only takes
// the focus where there is room for both.
const initialFocusEl = () => (hasNavRail() ? searchInput : list);

/** The pieces whose add is under way. */
const adding = new SvelteSet<string>();

/** Add a piece at the end, and say where it went. A second tap on a piece
 *  whose add is under way is a double tap: it adds nothing. A slow add says
 *  it is under way, as the row's spinner does. */
async function pick(pieceId: string, title: string) {
    if (adding.has(pieceId)) return;
    adding.add(pieceId);
    const waiting = m.setlists_addingTune({ title });
    const slow = setTimeout(() => {
        status = waiting;
    }, PENDING_DELAY_MS);
    const item = await add(pieceId).finally(() => {
        clearTimeout(slow);
        adding.delete(pieceId);
    });
    if (!item) {
        if (status === waiting) status = '';
        return;
    }
    const number =
        items.findIndex((it) => it.id === item.id) + 1 || items.length;
    lastAdded = { item, number };
    status = m.setlists_tuneAdded({ title, position: number });
}

/** Take the last tune added back out. Not while an add is under way: the
 *  last tune added is about to change. */
async function undo() {
    const added = lastAdded;
    if (!added || adding.size > 0) return;
    lastAdded = null;
    if (await remove(added.item.id)) {
        status = m.setlists_tuneTakenBack({ title: added.item.title });
    } else {
        lastAdded = added;
    }
}
</script>

<Sheet
	bind:open
	title={m.setlists_addTo({ name })}
	description={m.setlists_tuneCount({ count: items.length })}
	{initialFocusEl}
	height="tall"
	fullList={() => !!library.data && query === ''}
	scroll={false}
	bleed
	{footer}
>
	{#if library.isError && !library.data}
		<div class="px-4 shrink-0">
			<LoadFailure retry={() => library.refetch()} compact />
		</div>
	{/if}
	<div class="px-4 pb-1 shrink-0 space-y-2">
		<label class="flex items-center gap-2 rounded-lg border border-surface-200-800 px-3 py-2 pointer-coarse:min-h-12 text-surface-500">
			<Search size={16} class="shrink-0" />
			<input
				bind:this={searchInput}
				bind:value={query}
				type="search"
				placeholder={m.setlists_searchTunes()}
				aria-label={m.setlists_searchTunes()}
				class="w-full bg-transparent text-sm text-surface-900-100 focus:outline-none"
			/>
		</label>
		{#if hasArchived}
			<button
				type="button"
				aria-pressed={includeArchived}
				onclick={() => (includeArchived = !includeArchived)}
				class="chip gap-1.5 {$coarsePointer ? 'h-10 px-4' : 'h-8'} {includeArchived ? 'preset-filled-primary-100-900' : 'preset-outlined-surface-300-700'}"
			>
				<!-- A Material filter chip: the check shows once it is on. -->
				{#if includeArchived}<Check size={16} aria-hidden="true" />{/if}
				{m.partitions_includeArchived()}
			</button>
		{/if}
	</div>
	<div bind:this={list} tabindex="-1" role="group" aria-label={m.setlists_addTo({ name })} class="flex-1 overflow-y-auto scrollbar-hint pt-2 pb-2 focus:outline-none">
		{#if library.isPending}
			<!-- Enough rows to fill the sheet: it does not grow when the
			     library comes. -->
			<div class="px-4"><SkeletonList count={12} lines={2} /></div>
		{:else if shown.length === 0}
			<p class="text-surface-500 text-sm py-8 text-center">{m.common_noResults()}</p>
		{:else}
			{#each shown as piece (piece.id)}
				{@const at = numbers.get(piece.id)}
				{@const justAdded = lastAdded?.item.piece_id === piece.id}
				<button
					type="button"
					onclick={() => pick(piece.id, piece.title)}
					aria-busy={adding.has(piece.id) || undefined}
					class="relative row-press w-full flex items-center gap-3 px-4 py-2.5 text-left transition-colors {justAdded ? 'bg-primary-500/10 hover:bg-primary-500/20' : 'hover:bg-surface-200-800'}"
				>
					<span class="min-w-0 flex-1">
						<span class="block truncate text-sm font-medium {piece.is_active ? '' : 'text-surface-600-400'}">{piece.title}</span>
						{#if justAdded && lastAdded}
							<span class="block truncate text-xs font-semibold text-primary-800-200">{m.setlists_addedAt({ position: lastAdded.number })}</span>
						{:else if piece.composer}
							<span class="block truncate text-xs text-surface-500">{piece.composer}</span>
						{/if}
					</span>
					{#if !piece.is_active}
						<span class="badge preset-outlined-surface-500 shrink-0 text-xs">{m.partitions_archivedBadge()}</span>
					{/if}
					{#if at}
						<span aria-hidden="true" class="badge preset-tonal-surface shrink-0 text-xs font-semibold">{m.setlists_positions({ positions: at.join(' · ') })}</span>
						<span class="sr-only">{m.setlists_atPositions({ positions: at.join(', ') })}</span>
					{/if}
					<span class="size-8 shrink-0 rounded-full bg-primary-500/15 text-primary-800-200 flex items-center justify-center"><PendingSpinner pending={adding.has(piece.id)}><Plus size={18} /></PendingSpinner></span>
				</button>
			{/each}
		{/if}
	</div>
</Sheet>

<!-- The last tap and its undo, then the way out: the sheet stays open across
     taps, so something has to say the choice is over. -->
{#snippet footer()}
	<div class="flex items-center gap-2">
		<p role="status" class="min-w-0 flex-1 truncate text-sm text-surface-700-300">{status}</p>
		{#if lastAdded}
			<button type="button" class="btn preset-tonal shrink-0" disabled={adding.size > 0} onclick={undo}>{m.setlists_undo()}</button>
		{/if}
		<button type="button" class="btn preset-filled-primary-500 shrink-0" onclick={() => { open = false; }}>{m.common_done()}</button>
	</div>
{/snippet}
