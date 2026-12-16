<script lang="ts">
import { LoaderCircle, Wifi } from '@lucide/svelte';
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { onMount } from 'svelte';
import { getConnectionType } from '#lib/capacitor-network.ts';
import InstrumentCheckList from '#lib/components/InstrumentCheckList.svelte';
import InstrumentCheckRow from '#lib/components/InstrumentCheckRow.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { formatBytes } from '#lib/format.ts';
import { getKeepAll } from '#lib/offline/keep-all.ts';
import {
    getKeepInactive,
    getOfflineInstruments,
    initLibrary,
    libraryOffline,
    reconcile,
    setKeepInactive,
    setOfflineInstruments,
} from '#lib/offline/library.ts';
import * as m from '#lib/paraglide/messages.js';
import { offline } from '#lib/stores/network.ts';

const { data } = $props();

const slug = $derived(data.fanfare.slug);
// The line-up, then the instruments the band keeps sheet music for without
// playing them: a conductor keeps the full score offline like any part.
const instruments = $derived([
    ...(data.instruments as { id: string; kind: string }[]),
    ...((data.other_instruments ?? []) as { id: string; kind: string }[]),
]);
const myInstrumentId = $derived(
    data.musician.primary_instrument_id as string | null,
);

/**
 * Toggles being written. Counted rather than flagged so two taps in flight
 * don't clear each other's turn, and needed at all because reconcile only
 * reports 'syncing' after a manifest round-trip — a ticked box would stay
 * live in between.
 */
let inFlight = $state(0);
/**
 * Instruments whose parts are on this device. The picks are the whole state of
 * the feature — an empty one means nothing is kept — so they must never show
 * an intention, only what the device actually holds.
 */
let selected = $state<string[]>([]);
/** Whether the parts of inactive pieces are kept too. */
let keepInactive = $state(false);

onMount(async () => {
    await initLibrary(slug);
    // Ticks describe what the device holds, so they read from whether anything
    // is kept at all first — a stale pick left over from a device that stopped
    // keeping the library must not show as downloaded. No pick on a device that
    // is keeping one means it predates this setting and holds every part.
    if (!(await getKeepAll(slug))) return;
    selected =
        (await getOfflineInstruments(slug)) ?? instruments.map((i) => i.id);
    keepInactive = await getKeepInactive(slug);
});

const st = $derived($libraryOffline);
const enabled = $derived(st.enabled);
const syncing = $derived(st.state === 'syncing');

/** How far the running pass is with an instrument, or null when it has
 *  nothing left to fetch for it. */
function instrumentProgress(id: string): number | null {
    const entry = st.perInstrument[id];
    if (!syncing || !entry || entry.total === 0 || entry.done >= entry.total)
        return null;
    return entry.done / entry.total;
}

/** Downloads run on Wi-Fi; on cellular they wait (state 'blocked') rather than
 * spend mobile data behind the user's back. */
async function syncOpts(): Promise<{ force: boolean }> {
    return { force: (await getConnectionType()) !== 'cellular' };
}

/** Keep an instrument's parts on this device, or let them go. */
async function toggleInstrument(id: string, on: boolean) {
    // Set from the box rather than flipped, so a tap made before the stored
    // picks have loaded still does what the box shows.
    const others = selected.filter((x) => x !== id);
    const next = on ? [...others, id] : others;
    selected = next;
    // Unticking the last one forgets the whole library, this switch included.
    if (next.length === 0) keepInactive = false;
    inFlight += 1;
    try {
        await setOfflineInstruments(slug, next, await syncOpts());
    } finally {
        inFlight -= 1;
    }
}

/** Keep the parts of inactive pieces on this device too, or let them go. */
async function toggleKeepInactive(on: boolean) {
    keepInactive = on;
    inFlight += 1;
    try {
        await setKeepInactive(slug, on, await syncOpts());
    } finally {
        inFlight -= 1;
    }
}

async function downloadNow() {
    if (inFlight > 0) return;
    inFlight += 1;
    try {
        await reconcile(slug, { force: true });
    } finally {
        inFlight -= 1;
    }
}
</script>

<svelte:head>
	<title>{m.settings_offline()} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.settings_offline()} backHref={`/fanfare/${slug}/settings`} />

<section class="space-y-6">
	<div class="space-y-3">
		<div class="space-y-1">
			<h2 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400">{m.offline_keepAllTitle()}</h2>
			<p class="text-sm text-surface-600-400">{m.offline_keepAllHint()}</p>
		</div>

		{#if instruments.length > 0}
			<!--
				A download runs for as long as the library is big, so ticking
				another instrument meanwhile queues it rather than waiting. Only
				the ticked ones freeze: unticking mid-sync would have the running
				pass keep downloading parts already given up on, and then delete
				them — the pass is exact precisely because the pick only grows.
			-->
			<InstrumentCheckList>
				{#each instruments as inst (inst.id)}
					{@const picked = selected.includes(inst.id)}
					<InstrumentCheckRow
						kind={inst.kind}
						checked={picked}
						mine={inst.id === myInstrumentId}
						disabled={(picked && (inFlight > 0 || syncing)) || (!picked && $offline)}
						progress={picked ? instrumentProgress(inst.id) : null}
						busy={picked && syncing}
						onchange={(on) => toggleInstrument(inst.id, on)}
					/>
				{/each}
			</InstrumentCheckList>
		{/if}

		{#if selected.length > 0}
			<!-- Frozen during a sync for the same reason as a ticked instrument: the
			     running pass would download what is being given up. -->
			<div class="space-y-1">
				<Switch
					checked={keepInactive}
					disabled={inFlight > 0 || syncing || $offline}
					onCheckedChange={(e) => toggleKeepInactive(e.checked)}
					class="flex items-center justify-between gap-3"
				>
					<Switch.Label class="text-sm">{m.offline_keepArchived()}</Switch.Label>
					<Switch.Control>
						<Switch.Thumb />
					</Switch.Control>
					<Switch.HiddenInput />
				</Switch>
				<p class="text-sm text-surface-600-400">{m.offline_keepArchivedHint()}</p>
			</div>
		{/if}

		<div class="text-sm text-surface-600-400 min-h-5">
			{#if syncing}
				<span class="flex items-center gap-1.5">
					<LoaderCircle size={14} class="animate-spin" />{m.offline_syncing({ done: st.done, total: st.total })}
				</span>
			{:else if st.state === 'blocked'}
				<div class="flex items-center justify-between gap-2 flex-wrap">
					<span>{m.offline_cellularBlocked()}</span>
					<button type="button" class="btn btn-sm preset-tonal" onclick={downloadNow} disabled={inFlight > 0}>
						{m.offline_downloadNow()}
					</button>
				</div>
			{:else if st.state === 'error'}
				<div class="flex items-center justify-between gap-2 flex-wrap text-error-600-400">
					<span>{m.offline_syncError()}</span>
					<button type="button" class="btn btn-sm preset-tonal" onclick={downloadNow} disabled={inFlight > 0}>
						{m.offline_retry()}
					</button>
				</div>
			{:else if enabled && st.failed > 0}
				<div class="flex items-center justify-between gap-2 flex-wrap">
					<span>{m.offline_partialSummary({ size: formatBytes(st.bytes), failed: st.failed })}</span>
					<button type="button" class="btn btn-sm preset-tonal" onclick={downloadNow} disabled={inFlight > 0}>
						{m.offline_retry()}
					</button>
				</div>
			{:else if enabled && st.bytes > 0}
				{m.offline_savedSummary({ size: formatBytes(st.bytes) })}
			{:else if enabled}
				{m.offline_savedGeneric()}
			{:else}
				<span class="flex items-center gap-1.5"><Wifi size={14} />{m.offline_wifiNote()}</span>
			{/if}
		</div>
	</div>
</section>
