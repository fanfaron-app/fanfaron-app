<script lang="ts">
// What a screen puts where the content would have been when the read behind it
// failed and there is nothing else to show.
//
// One component because the alternative is one reading of "are we offline?" per
// screen, and they must not disagree about the same failure: a musician who
// walks from the events list into a piece should not be told the network is fine
// on one and gone on the other. It also keeps a failure from looking like an
// answer — the branch this replaced in several places was a skeleton, which says
// "nearly there", or nothing at all, which reads as an empty band.
//
// The retry is the caller's, because only the caller knows what to re-run: a
// query refetches, a route re-runs its load. It is worth offering in both
// branches — offline the flag may be a stale guess, and either way the tap is
// the one thing the musician can do.
import { TriangleAlert, WifiOff } from '@lucide/svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import * as m from '#lib/paraglide/messages.js';
import { offline } from '#lib/stores/network.ts';

interface Props {
    retry: () => void;
    /** Inline form, for a master list or a section inside a card. */
    compact?: boolean;
    /** HTTP status, where the caller has one to show. */
    status?: number;
}

const { retry, compact = false, status }: Props = $props();

// Offline covers: a failed fetch flipped the store, or a load threw 503 with
// nothing cached. Everything else is an error of unknown cause, so the other
// branch names none — it used to say "Connection error", which is a cause, and
// the wrong one for a 500.
//
// Deliberately not `navigator.onLine` on top of the store. The store is already
// seeded from it at startup, so reading it here adds no case; what it adds is a
// second opinion that nothing can correct, since a link that never dropped never
// fires the event that would clear it. A browser lagging behind the interface
// would keep every failure labelled a network failure for the rest of the
// session, including the ones a server answered. See stores/network.ts.
const showOffline = $derived($offline || status === 503);

const message = $derived(
    showOffline ? m.offline_unavailable() : m.error_heading(),
);
</script>

{#if compact}
	<div class="text-center py-4 space-y-2">
		<p class="text-surface-600-400 text-sm">{message}</p>
		<button type="button" class="btn preset-tonal text-sm" onclick={retry}>
			{m.error_retry()}
		</button>
	</div>
{:else}
	<EmptyState icon={showOffline ? WifiOff : TriangleAlert} {message}>
		{#if status !== undefined && !showOffline}
			<p class="text-xs">{m.error_status({ status })}</p>
		{/if}
		<button type="button" class="btn preset-tonal" onclick={retry}>
			{m.error_retry()}
		</button>
	</EmptyState>
{/if}
