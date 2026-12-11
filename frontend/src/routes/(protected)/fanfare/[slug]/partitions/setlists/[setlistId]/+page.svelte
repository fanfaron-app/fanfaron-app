<script lang="ts">
import { ListMusic, ListPlus, Pencil, Share2 } from '@lucide/svelte';
import { hasTwoPanes } from '#lib/breakpoints.ts';
import EmptyState from '#lib/components/EmptyState.svelte';
import Fab from '#lib/components/Fab.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PlayLink from '#lib/components/PlayLink.svelte';
import TuneDuration from '#lib/components/TuneDuration.svelte';
import { createDetailQuery } from '#lib/detail-query.svelte.ts';
import { tunesLength, tunesLine } from '#lib/duration.ts';
import {
    ALL_SCOPE,
    READ_PARAM,
    setlistHref,
    setlistTuneHref,
} from '#lib/nav.ts';
import { readableNow } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { shareThing } from '#lib/share.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { beforeNavigate, goto } from '$app/navigation';
import { page } from '$app/state';

interface Item {
    id: string;
    piece_id: string;
    title: string;
    composer: string | null;
    /** Absent from a copy cached before the API sent it. */
    duration_seconds?: number | null;
    position: number;
}

/** What the page reads of the setlist the load returns. */
interface SetlistDetail {
    id: string;
    name: string;
    /** The code of its short link. Absent from a copy cached before the API
     *  sent it. */
    share_code?: string;
    items: Item[];
}

const { data } = $props();

// Watch the entry the load filled: the refreshed copy replaces a cached one on
// screen, and a deleted setlist sends the reader back to the list.
const query = createDetailQuery<SetlistDetail>(
    () => ({
        queryKey: data.queryKey,
        path: data.path,
        initial: data.setlist as SetlistDetail,
    }),
    () => ({ href: listHref, enabled: true }),
);
const setlist = $derived(query.data);

const slug = $derived(data.fanfare.slug);
const setlistId = $derived(setlist.id);
const isBoard = $derived(data.musician?.is_board ?? false);

const scopeSlug = $derived(page.params.slug);
const isAll = $derived(scopeSlug === ALL_SCOPE);

const name = $derived(setlist.name);
const items = $derived(setlist.items);
/** How long it lasts, or null when no tune has a duration. */
const length = $derived(tunesLength(items));
const subtitle = $derived(tunesLine(items.length, length));

const listHref: string = $derived(
    isAll
        ? '/fanfare/all/partitions/setlists'
        : `/fanfare/${slug}/partitions/setlists`,
);

const editHref = $derived(setlistHref({ isAll, slug, setlistId, edit: true }));
/** The API path the tune's own load fetches, setlist context included. */
function tunePath(item: Item, index: number): string {
    const context = `?setlist=${encodeURIComponent(setlistId)}&pos=${encodeURIComponent(index)}`;
    return `/api/fanfare/${slug}/pieces/${item.piece_id}${context}`;
}

/** Where a tune of the setlist opens: its piece, or full-screen with `read`. */
function tuneHref(item: Item, index: number, read = false): string {
    return setlistTuneHref({
        isAll,
        slug,
        pieceId: item.piece_id,
        setlistId,
        position: index,
        read,
    });
}

// The play button of the setlists list asks for the setlist read: its first
// tune opens full-screen, on any screen.
const play = $derived(page.url.searchParams.has(READ_PARAM));

// On desktop the tunes live in the master pane, so — like the piece library —
// preselect the first tune and show its piece in the detail pane (mail-like).
// On mobile the master is hidden, so this page shows the tunes itself. An empty
// setlist has nothing to preselect: the desktop pane then shows the empty state.
let resolved = $state(false);
// The current check. It stops once the page is gone or a navigation starts,
// the musician's or this page's own.
let paneRun = { left: false };
$effect(() => {
    const run = { left: false };
    paneRun = run;
    void resolvePane(run);
    return () => {
        run.left = true;
    };
});
beforeNavigate(() => {
    paneRun.left = true;
});
/** Pick what the detail pane shows, or open the first tune to be read.
 *  `run.left` turns true once this page is gone or a navigation starts. A tap
 *  made during the checks wins: these navigations would cancel it, or undo it
 *  once done. */
async function resolvePane(run: { left: boolean }) {
    // Same rule as the preselect below: go only where the page can be drawn.
    // Offline, an uncached first tune leaves the setlist on screen instead.
    if (
        play &&
        items.length > 0 &&
        (await readableNow(tunePath(items[0], 0)))
    ) {
        if (run.left) return;
        goto(tuneHref(items[0], 0, true), { replace: true });
        return;
    }
    if (!hasTwoPanes()) {
        resolved = true;
        return;
    }
    // Same rule as the library: preselect only what the pane can draw. The
    // path carries the setlist context, because that is the URL the tune's load
    // fetches and therefore the one that would have been cached.
    if (items.length > 0 && (await readableNow(tunePath(items[0], 0)))) {
        if (run.left) return;
        goto(tuneHref(items[0], 0), { replace: true });
        return;
    }
    resolved = true;
}

const headerActions: HeaderAction[] = $derived([
    {
        icon: Share2,
        label: m.setlists_shareSetlist(),
        onclick: () =>
            shareThing({
                slug,
                kind: 'setlist',
                id: setlistId,
                code: setlist.share_code,
                title: name,
                text: m.setlists_tuneCount({ count: items.length }),
            }),
        // Works offline: the code is in the copy the app keeps.
        offlineSafe: true,
    },
    ...(isBoard
        ? [
              {
                  icon: Pencil,
                  label: m.setlists_editSetlist(),
                  href: editHref,
              },
          ]
        : []),
]);
</script>

<svelte:head>
	<title>{name} - {data.fanfare.name} - Fanfaron.app</title>
</svelte:head>

<PageHeader
	title={name}
	{subtitle}
	backHref={listHref}
	actions={headerActions}
/>

<!-- Mobile: the master pane is hidden, so the setlist's tunes live here. On
     desktop the master shows them and the first tune is preselected, so this
     block stays hidden and desktop only ever shows the empty state below. Asked
     to play, the page goes on to the reader: the list waits until that is
     settled, so it does not flash on screen first. -->
{#if !play || resolved}
<section class="expanded:hidden">
	{#if items.length === 0}
		{@render empty()}
	{:else}
		<ol class="space-y-0.5">
			{#each items as item, index (item.id)}
				<li class="relative">
					<a
						href={tuneHref(item, index)}
						class="flex items-center gap-2 rounded-lg pl-3 pr-14 py-2.5 border-2 border-transparent hover:bg-surface-100-900 transition-colors"
					>
						<span class="size-6 shrink-0 rounded-md bg-surface-200-800 text-surface-500 text-xs font-bold flex items-center justify-center tabular-nums">{index + 1}</span>
						<span class="min-w-0 flex-1">
							<span class="block font-medium text-sm line-clamp-1">{item.title}</span>
							{#if item.composer}
								<span class="block text-xs text-surface-400 line-clamp-1">{item.composer}</span>
							{/if}
						</span>
						<TuneDuration seconds={item.duration_seconds} timed={length !== null} />
					</a>
					<PlayLink href={tuneHref(item, index, true)} name={item.title} />
				</li>
			{/each}
		</ol>
	{/if}
</section>
{/if}

{#if isBoard && (!play || resolved)}
	<Fab href={editHref} label={m.setlists_editSetlist()}>
		{#snippet icon()}
			<Pencil size={24} />
		{/snippet}
	</Fab>
{/if}

<!-- Desktop: reached only for an empty setlist (a non-empty one redirects to its
     first tune). -->
{#if resolved}
	<section class="hidden expanded:block">
		{@render empty()}
	</section>
{/if}

{#snippet empty()}
	<EmptyState icon={ListMusic} message={m.setlists_emptyTunes()}>
		{#if isBoard}
			<a href={editHref} class="btn preset-filled-primary-500 gap-2">
				<ListPlus />{m.setlists_addTune()}
			</a>
		{/if}
	</EmptyState>
{/snippet}
