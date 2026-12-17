<script lang="ts">
import { Copy, ListMusic, ListPlus, Trash2, X } from '@lucide/svelte';
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { createMutation } from '@tanstack/svelte-query';
import { untrack } from 'svelte';
import { flip } from 'svelte/animate';
import { type DndEvent, dragHandleZone, TRIGGERS } from 'svelte-dnd-action';
import { verticalDragAxis } from '#lib/actions/verticalDragAxis.ts';
import { apiFetch } from '#lib/api.ts';
import { AutoSaver, refusal, type SaveBatch } from '#lib/autosave.svelte.ts';
import AutoSaveStatus from '#lib/components/AutoSaveStatus.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import DragHandle from '#lib/components/DragHandle.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import FieldSaveState from '#lib/components/FieldSaveState.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import TuneAddSheet from '#lib/components/TuneAddSheet.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { writeDelete, writeJson } from '#lib/mutations/write.ts';
import { ALL_SCOPE, setlistTuneHref } from '#lib/nav.ts';
import { writesBlocked } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import type { SetlistItem, SetlistTunes } from '#lib/queries/setlists.ts';
import { followUp, invalidateSection } from '#lib/query.ts';
import { duplicateSetlist } from '#lib/setlist-duplicate.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { offline } from '#lib/stores/network.ts';
import { toaster } from '#lib/toast.ts';
import { goto, refreshAll } from '$app/navigation';
import { page } from '$app/state';

type Item = SetlistItem;

const { data } = $props();
const slug = $derived(data.fanfare.slug);
const setlistId = $derived(data.setlist.id as string);

// Navigation stays under the current scope (/all keeps ?f), while API calls
// always target the real band (data.fanfare.slug).
const scopeSlug = $derived(page.params.slug);
const isAll = $derived(scopeSlug === ALL_SCOPE);
const listHref = $derived(
    isAll
        ? '/fanfare/all/partitions/setlists'
        : `/fanfare/${slug}/partitions/setlists`,
);
const detailHref = $derived(
    isAll
        ? `/fanfare/all/partitions/setlists/${setlistId}?f=${slug}`
        : `/fanfare/${slug}/partitions/setlists/${setlistId}`,
);

// Only the board edits setlists; a non-board arrival falls back to the read view.
$effect(() => {
    if (!data.musician?.is_board) goto(detailHref);
});

// Overridable deriveds: they track the loaded data (so navigating between
// setlists resets them) yet can be reassigned locally for optimistic updates.
let name = $derived(data.setlist.name as string);
let active = $derived(data.setlist.is_active !== false);
let items = $derived(data.setlist.items as Item[]);

// After a mutation, invalidate the setlists list (reading master body) and this
// setlist's detail, then re-run the loader: `name`/`items` below derive from
// data.setlist, so they only pick up added/removed tunes once the load reruns.
// Invalidating first matters — otherwise the loader's queryClient.query would
// serve the entry it just cached.
async function refresh() {
    invalidateSection('setlists', 'setlist');
    await refreshAll();
}

/** The line the writes to this setlist's tunes wait in. */
const tunesScope = $derived(`setlist-tunes-${setlistId}`);

/** The path of this setlist in the API. */
function setlistPath(): string {
    return `/api/fanfare/${slug}/setlists/${setlistId}`;
}

/** Where a tune opens: its piece, in the setlist's order. */
function tuneHref(item: Item, index: number): string {
    return setlistTuneHref({
        isAll,
        slug,
        pieceId: item.piece_id,
        setlistId,
        position: index,
    });
}

// --- Reorder (drag & drop) ---
// Snapshot the pre-drag order (taken on the first consider) so a rejected
// reorder rolls back instead of leaving the list out of sync with the server.
let orderBeforeDrag: Item[] | null = null;
function handleConsider(e: CustomEvent<DndEvent<Item>>) {
    // A keyboard drop ends with a consider and no finalize: the drag is over.
    if (e.detail.info.trigger === TRIGGERS.DRAG_STOPPED) {
        orderBeforeDrag = null;
    } else if (orderBeforeDrag === null) {
        orderBeforeDrag = [...items];
    }
    items = e.detail.items;
}
// The reading master shows the tune order, and the tunes read from the
// setlist take their neighbours from it. A refused order reloads the one the
// server holds: with several drags in flight, no local copy is sure to match.
const orderMutation = createMutation(() => ({
    mutationFn: (order: Item[]) =>
        writeJson('PATCH', `${setlistPath()}/items`, {
            item_ids: order.map((i) => i.id),
        }),
    scope: { id: tunesScope },
    meta: { invalidates: [['setlists'], ['setlist'], ['piece']] },
    onError: () => {
        toaster.error({ description: m.setlists_failedToReorderTunes() });
        void refresh();
    },
}));

/** Save the order the drop left. */
function handleFinalize(e: CustomEvent<{ items: Item[] }>) {
    const previous = orderBeforeDrag;
    orderBeforeDrag = null;
    // Dropping already moved the row on screen (handleConsider), so a refused
    // reorder has to be put back — the same rollback a failed request does.
    if (writesBlocked()) {
        if (previous) items = previous;
        return;
    }
    items = e.detail.items;
    orderMutation.mutate(items);
}

// --- Remove a tune ---
// The row goes at once; a refused removal reloads the setlist the server
// holds. Adding or removing a tune changes the setlist and its count in the
// list.
const removeTuneMutation = createMutation(() => ({
    mutationFn: (itemId: string) =>
        writeDelete(`${setlistPath()}/items/${itemId}`),
    scope: { id: tunesScope },
    meta: { invalidates: [['setlists'], ['setlist']] },
    onError: (err: Error) => {
        toaster.error({
            description: writeErrorMessage(err, m.setlists_failedToRemoveTune),
        });
        return followUp(refresh());
    },
}));

/** Take a tune out of the setlist. Resolves to whether the server took it. */
async function removeTune(itemId: string): Promise<boolean> {
    if (writesBlocked()) return false;
    items = items.filter((i) => i.id !== itemId);
    try {
        await removeTuneMutation.mutateAsync(itemId);
        return true;
    } catch {
        return false;
    }
}

// --- Add tunes (TuneAddSheet) ---
let addOpen = $state(false);

// The server puts each tune after the last one it holds, so the adds go one
// after the other: two in flight could get the same place. The removals and
// the new orders join the same line, so that an order never reaches the
// server before a tune it lists. Each answer is the whole setlist, which the
// list takes as is; the loader does not need to run again.
const addTuneMutation = createMutation(() => ({
    mutationFn: (pieceId: string) =>
        writeJson<SetlistTunes>('POST', `${setlistPath()}/items`, {
            piece_id: pieceId,
        }),
    scope: { id: tunesScope },
    meta: { invalidates: [['setlists'], ['setlist']] },
    onError: (err: Error) => {
        toaster.error({
            description: writeErrorMessage(err, m.setlists_failedToAddTune),
        });
    },
}));

/** Add a piece at the end of the setlist, and return the tune added. */
async function addTune(pieceId: string): Promise<Item | null> {
    if (writesBlocked()) return null;
    try {
        const setlist = await addTuneMutation.mutateAsync(pieceId);
        items = setlist.items;
        return setlist.items.at(-1) ?? null;
    } catch {
        return null;
    }
}

// --- Rename: saved when the field is left (see AutoSaver) ---
// Reset only when another setlist opens. Following the saved name instead would
// wipe what is typed while a save is under way.
let draftName = $derived.by(() => {
    if (!setlistId) return '';
    return untrack(() => name);
});

// Reset only when another setlist opens, as the name.
let draftActive = $derived.by(() => {
    if (!setlistId) return true;
    return untrack(() => active);
});

/** The fields that differ from the saved ones, with their value. */
const pending = $derived.by(() => {
    const changed: Record<string, string> = {};
    if (draftName.trim() !== name) changed.name = draftName.trim();
    if (draftActive !== active) changed.active = String(draftActive);
    return changed;
});

/** Build the save of what changed. An empty name cannot be sent: the field
 *  says it is required instead. */
function prepare(include: (field: string) => boolean): SaveBatch | null {
    const newName = pending.name;
    const sendName = newName !== undefined && newName !== '' && include('name');
    const sendActive = pending.active !== undefined && include('active');
    if (!sendName && !sendActive) return null;
    const newActive = draftActive;
    const body: { name?: string; is_active?: boolean } = {};
    if (sendName) body.name = newName;
    if (sendActive) body.is_active = newActive;
    return {
        fields: [
            ...(sendName ? ['name'] : []),
            ...(sendActive ? ['active'] : []),
        ],
        run: async () => {
            const response = await apiFetch(setlistPath(), {
                method: 'PATCH',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify(body),
            });
            if (!response.ok) return refusal(response);
            if (sendName && newName !== undefined) name = newName;
            if (sendActive) active = newActive;
            // A setlist being deleted has nothing left to load.
            if (!deleting) await refresh();
            return null;
        },
    };
}

const saver = new AutoSaver({ prepare, pending: () => pending });

// --- Duplicate and delete ---
let confirmDelete = $state(false);
let deleting = false;
/** A copy is being made or opened: a second tap must not make another. */
let duplicating = $state(false);
const headerActions: HeaderAction[] = $derived([
    {
        icon: Copy,
        label: m.setlists_duplicate(),
        pending: duplicating,
        // Tapping here leaves the name field, which starts saving it: the copy
        // waits for that save and takes the name the server then holds.
        onclick: async () => {
            if (duplicating) return;
            duplicating = true;
            try {
                await saver.save();
                await duplicateSetlist({ isAll, slug, setlistId, name });
            } finally {
                duplicating = false;
            }
        },
    },
    {
        icon: Trash2,
        label: m.setlists_delete(),
        onclick: () => {
            confirmDelete = true;
        },
    },
]);
// The tunes read from the setlist lose their place in it.
const deleteMutation = createMutation(() => ({
    mutationFn: () => writeDelete(setlistPath()),
    meta: { invalidates: [['setlists'], ['setlist'], ['piece']] },
    onSuccess: () => followUp(goto(listHref)),
    onError: () => {
        deleting = false;
        saver.reclaim();
    },
}));

/** Delete the setlist and go back to the list. Resolves to why it failed, for
 *  the dialog. */
async function doDelete(): Promise<string | undefined> {
    if (writesBlocked() || deleting) return;
    deleting = true;
    // A name not yet saved would hold the page: it is about to go.
    saver.release();
    try {
        await deleteMutation.mutateAsync();
    } catch (err) {
        return writeErrorMessage(err, m.setlists_failedToDelete);
    }
}
</script>

<svelte:head>
	<title>{m.setlists_editSetlist()} - {data.fanfare.name} - Fanfaron.app</title>
</svelte:head>

<PageHeader title={m.setlists_editSetlist()} backHref={detailHref} actions={headerActions} />

<section class="space-y-5">
	<!-- No Save button: the name saves when its field is left (see AutoSaver),
	     and Enter saves it too. The tunes below save on each change. -->
	<form
		class="space-y-1"
		aria-busy={saver.busy}
		onsubmit={(e) => {
			e.preventDefault();
			saver.save();
		}}
	>
		<AutoSaveStatus {saver} />
		<!-- Offline the name cannot be saved, so it cannot be changed either. -->
		<fieldset disabled={$offline} class="min-w-0">
		<label class="label">
			<span class="field-label">{m.setlists_namePlaceholder()}</span>
			<input
				class="input"
				type="text"
				bind:value={draftName}
				maxlength="200"
				placeholder={m.setlists_namePlaceholder()}
				aria-invalid={draftName.trim() === '' || !!saver.errorFor('name')}
				aria-describedby="name-note"
				onblur={() => saver.save()}
			/>
		</label>
		{#if draftName.trim() === ''}
			<p id="name-note" class="text-xs text-error-600-400">{m.setlists_nameRequired()}</p>
		{:else}
			<FieldSaveState {saver} field="name" id="name-note" />
		{/if}
		<div class="space-y-1 pt-3">
			<!-- On when archived: the API keeps the opposite, `is_active`. -->
			<Switch
				checked={!draftActive}
				onCheckedChange={(e) => {
					draftActive = !e.checked;
					saver.save();
				}}
				class="flex items-center justify-between gap-3"
			>
				<Switch.Label class="text-sm font-medium">{m.setlists_archived()}</Switch.Label>
				<Switch.Control>
					<Switch.Thumb />
				</Switch.Control>
				<Switch.HiddenInput aria-describedby="active-hint" />
			</Switch>
			<p id="active-hint" class="text-xs text-surface-600-400">{m.setlists_archivedHint()}</p>
			<FieldSaveState {saver} field="active" />
		</div>
		</fieldset>
	</form>

	{#if items.length === 0}
		<EmptyState icon={ListMusic} message={m.setlists_emptyTunes()}>
			<button type="button" onclick={() => (addOpen = true)} class="btn preset-filled-primary-500 gap-2">
				<ListPlus />{m.setlists_addTune()}
			</button>
		</EmptyState>
	{:else}
		<div class="space-y-2">
			<p class="text-sm text-surface-500">{m.setlists_tuneCount({ count: items.length })}</p>
			<ol
				class="space-y-1.5"
				use:dragHandleZone={{ items, flipDurationMs: 150, dropTargetStyle: {}, zoneTabIndex: -1 }} use:verticalDragAxis
				onconsider={handleConsider}
				onfinalize={handleFinalize}
			>
				{#each items as item, index (item.id)}
					<li
						animate:flip={{ duration: 150 }}
						class="flex items-center gap-2 rounded-lg border border-surface-200-800 px-2 py-2"
					>
						<DragHandle name={item.title} />
						<!-- The number the reader and the sheet give the tune. -->
						<span aria-hidden="true" class="size-6 shrink-0 rounded-md bg-surface-200-800 text-xs font-bold flex items-center justify-center">{index + 1}</span>
						<a href={tuneHref(item, index)} class="min-w-0 flex-1">
							<span class="block font-medium text-sm line-clamp-1">{item.title}</span>
							{#if item.composer}
								<span class="block text-xs text-surface-400 line-clamp-1">{item.composer}</span>
							{/if}
						</a>
						<button
							type="button"
							onclick={() => removeTune(item.id)}
							aria-label={m.setlists_removeTune()}
							class="shrink-0 rounded-md p-1.5 text-error-600-400 hover:bg-error-500/10 transition-colors"
						>
							<X size={16} />
						</button>
					</li>
				{/each}
			</ol>
			<!-- At the end of the list, where the tunes it adds go. -->
			<button type="button" onclick={() => (addOpen = true)} class="btn preset-tonal w-full justify-center gap-2">
				<ListPlus />{m.setlists_addTune()}
			</button>
		</div>
	{/if}
</section>

<TuneAddSheet bind:open={addOpen} {slug} name={draftName.trim() || name} {items} add={addTune} remove={removeTune} />

<ConfirmDialog
	bind:open={confirmDelete}
	description={m.setlists_deleteConfirm()}
	confirmLabel={m.setlists_delete()}
	onConfirm={doDelete}
/>
