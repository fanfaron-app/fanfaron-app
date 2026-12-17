<script lang="ts">
import { FileMusic, Plus } from '@lucide/svelte';
import { untrack } from 'svelte';
import { hasTwoPanes } from '#lib/breakpoints.ts';
import EmptyState from '#lib/components/EmptyState.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PaneCreate from '#lib/components/PaneCreate.svelte';
import { readableNow } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { piecesProbeOptions } from '#lib/queries/probes.ts';
import { fetchServerFirst, qk } from '#lib/query.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { pieceSearch } from '#lib/stores/pieceSearch.svelte.ts';
import { beforeNavigate, goto } from '$app/navigation';

const { data } = $props();

const slug = $derived(data.fanfare.slug);

const headerActions: HeaderAction[] = $derived([
    pieceSearch.archivesToggle(),
    {
        icon: Plus,
        label: m.partitions_newPiece(),
        href: `/fanfare/${slug}/partitions/new`,
    },
]);

// On desktop the detail pane can't just sit empty beside the list, so we
// preselect the first piece (mail-like). On mobile this pane is hidden behind
// the full-screen list, so we skip the work entirely. An empty library shows
// an onboarding state instead of the misleading "select a piece" hint.
let resolved = $state(false);
let libraryEmpty = $state(false);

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

/** Whether the band has any piece at all, inactive ones included. A failed
 *  check says yes: the library is not claimed empty on a guess. */
async function hasAnyPiece(): Promise<boolean> {
    try {
        const probe = await fetchServerFirst(piecesProbeOptions(slug, 'all'));
        return probe.items.length > 0;
    } catch {
        return true;
    }
}

/** Pick what the detail pane shows. `run.left` turns true once this page is
 *  gone or a navigation starts. */
async function resolvePane(run: { left: boolean }) {
    if (!hasTwoPanes()) return;
    // The piece opened beside the list is one of the list: an archived one
    // when the list shows the archives, as it may after a band switch.
    const filter = untrack(() =>
        pieceSearch.showArchived ? 'archived' : 'active',
    );
    try {
        const first = await fetchServerFirst(piecesProbeOptions(slug, filter));
        const firstId = first.items[0]?.id ?? null;
        // The second condition is the offline one: this navigation is ours,
        // not the musician's, so it goes nowhere the pane cannot draw.
        // Sending it at a piece whose detail was never cached would answer
        // a tap nobody made with an error, and `replace` would eat the
        // list's history entry doing it. The neutral hint is a better
        // landing, and every piece that *is* on the device still opens from
        // the list.
        if (!firstId) {
            // No piece of the list. The library is empty only if it holds
            // no piece of the other kind either.
            libraryEmpty = !(await hasAnyPiece());
        } else if (await readableNow(qk.piece(slug, firstId))) {
            // A tap made during the fetches wins: this navigation would
            // cancel it, or undo it once done.
            if (run.left) return;
            goto(`/fanfare/${slug}/partitions/${firstId}`, {
                replace: true,
            });
            return;
        }
    } catch {
        // Offline or error: don't claim the library is empty; show the neutral
        // hint (the master list may still render pieces from the cache).
    }
    resolved = true;
}
</script>

<svelte:head>
	<title>{m.partitions_heading()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader
	title={pieceSearch.showArchived ? m.partitions_headingArchived() : m.partitions_heading()}
	actions={headerActions}
	search={pieceSearch}
/>

{#if resolved}
	<EmptyState icon={FileMusic} message={libraryEmpty ? m.partitions_noPieces() : m.partitions_selectHint()}>
		<PaneCreate href="/fanfare/{slug}/partitions/new" label={m.partitions_newPiece()} />
	</EmptyState>
{/if}
