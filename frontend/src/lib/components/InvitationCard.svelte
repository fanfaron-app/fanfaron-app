<script module lang="ts">
// Kept here, out of the card, so that the instrument picked stays picked when
// the card mounts again: the invitation reopened from the feed, or the window
// crossing the breakpoint of the activity page.
const picked: Record<string, string> = $state({});
</script>

<script lang="ts">
import { Check, Crown } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import { WriteError, writeErrorMessage } from '#lib/errors.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { blockedOffline, offlineGuard } from '#lib/offline/guard.ts';
import { writeJson } from '#lib/mutations/write.ts';
import * as m from '#lib/paraglide/messages.js';
import { apiQuery, followUp, qk, queryClient } from '#lib/query.ts';
import { auth, type Fanfare } from '#lib/stores/auth.ts';
import { coarsePointer } from '#lib/stores/device.ts';

interface Props {
    fanfare: Fanfare;
    /** The level of the band's name: under the page's title, or under a list
     *  heading. */
    headingLevel?: 2 | 3;
}

interface InvitationPreview {
    instruments: { id: string; kind: string }[];
}

let { fanfare, headingLevel = 3 }: Props = $props();

const uid = $props.id();

const query = createQuery(() => ({
    queryKey: qk.invitation(fanfare.slug),
    queryFn: () =>
        apiQuery<InvitationPreview>(`/api/fanfare/${fanfare.slug}/invitation`),
}));

// A preview that failed for good leaves no list: the invitation can still be
// joined, just without the question.
const loading = $derived(query.isPending);
const instruments = $derived(query.data?.instruments ?? []);
// Nothing to pick and nothing to explain: when wide enough, the card fits on
// one line, its actions beside the name.
const compact = $derived(
    !loading && instruments.length === 0 && !fanfare.is_board,
);

let error = $state('');
let declineOpen = $state(false);

/** Pick an instrument, or drop it when it was already picked. */
function togglePick(id: string) {
    picked[fanfare.slug] = picked[fanfare.slug] === id ? '' : id;
}

// The account's bands change: the shell is drawn from them.
const joinMutation = createMutation(() => ({
    mutationFn: (instrumentId: string | null) =>
        writeJson('POST', `/api/fanfare/${fanfare.slug}/invitations/accept`, {
            primary_instrument_id: instrumentId,
        }),
    onSuccess: () => {
        delete picked[fanfare.slug];
        return followUp(auth.check(true));
    },
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.dashboard_failedToAccept);
        if (err instanceof WriteError && err.status === 400) {
            // The picked instrument is gone from the band: drop it and show
            // the instruments the band has now.
            picked[fanfare.slug] = '';
            queryClient.invalidateQueries({
                queryKey: qk.invitation(fanfare.slug),
            });
        }
    },
}));

const declineMutation = createMutation(() => ({
    mutationFn: () =>
        writeJson('POST', `/api/fanfare/${fanfare.slug}/invitations/decline`),
    onSuccess: () => followUp(auth.check(true)),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.dashboard_failedToDecline);
    },
}));

const busy = $derived(joinMutation.isPending || declineMutation.isPending);

/** Join the band, with the picked instrument if there is one. */
function join() {
    if (blockedOffline()) return;
    error = '';
    joinMutation.mutate(picked[fanfare.slug] || null);
}

/** Decline the invitation for good, once confirmed. */
function decline() {
    if (blockedOffline()) return;
    error = '';
    declineMutation.mutate();
}
</script>

{#snippet actions()}
	<button
		use:offlineGuard
		type="button"
		class="btn preset-filled-primary-500 {$coarsePointer ? 'h-12' : ''}"
		disabled={busy || loading}
		onclick={join}
	>
		{joinMutation.isPending ? m.join_joining() : m.join_submit()}
	</button>
	<button
		use:offlineGuard
		type="button"
		class="btn hover:preset-tonal text-primary-800-200 {$coarsePointer ? 'h-12' : ''}"
		disabled={busy}
		onclick={() => (declineOpen = true)}
	>
		{m.dashboard_decline()}
	</button>
{/snippet}

<!-- The actions are drawn once and moved by the grid: a second copy, hidden
     when the preview arrives, would catch a click aimed at the first. Whether
     the actions fit beside the name depends on the card's width, not the
     window's: the card is narrow in the detail pane of a wide window. The
     width leaves room for the longest labels, in Spanish. -->
<section
	class="card preset-outlined-warning-500 p-5 @container"
	aria-labelledby="{uid}-name"
>
	<div class="grid grid-cols-1 gap-x-4 gap-y-5 {compact ? '@min-[32rem]:grid-cols-[minmax(0,1fr)_auto]' : ''}">
		<div class="flex items-center gap-4">
			<BandAvatar logo={fanfare.logo} name={fanfare.name} size={56} />
			<div class="min-w-0 grow space-y-1">
				<svelte:element this={`h${headingLevel}`} id="{uid}-name" class="text-xl font-semibold wrap-anywhere">{fanfare.name}</svelte:element>
				{#if fanfare.tagline}
					<p class="text-sm text-surface-700-300">{fanfare.tagline}</p>
				{/if}
				{#if fanfare.is_board}
					<span class="badge preset-tonal-warning gap-1.5">
						<Crown size={14} aria-hidden="true" />
						{m.dashboard_boardInvite()}
					</span>
				{/if}
			</div>
		</div>

		{#if instruments.length > 0}
			<fieldset class="space-y-2.5">
				<legend class="text-sm font-semibold">
					{m.dashboard_instrumentLegend()}
					<span class="font-normal text-surface-600-400">{m.dashboard_instrumentOptional()}</span>
				</legend>
				<div class="flex flex-wrap gap-2">
					{#each instruments as inst (inst.id)}
						{@const chosen = picked[fanfare.slug] === inst.id}
						<button
							type="button"
							class="chip gap-1.5 {$coarsePointer ? 'h-10 px-4' : 'h-8'} {chosen ? 'preset-filled-primary-100-900' : 'preset-outlined-surface-300-700'}"
							aria-pressed={chosen}
							disabled={busy}
							onclick={() => togglePick(inst.id)}
						>
							<!-- The leading icon turns into a check once picked, as a
							     Material filter chip does. -->
							{#if chosen}<Check size={16} aria-hidden="true" />{:else}<InstrumentIcon kind={inst.kind} size={16} />{/if}
							{instrumentKindLabel(inst.kind)}
						</button>
					{/each}
				</div>
			</fieldset>
		{:else if fanfare.is_board && !loading}
			<p class="text-sm text-surface-700-300">{m.dashboard_boardSetupHint()}</p>
		{/if}

		{#if error}
			<p class="col-span-full text-sm text-error-600-400" role="alert">{error}</p>
		{/if}

		<!-- Stacked on a phone with Join on top; one row on a wider screen with
		     Join on the right, where MD3 puts the main action. In a compact card,
		     that row sits beside the name. -->
		<div class="flex flex-col medium:flex-row-reverse medium:justify-start gap-2 {compact ? '@min-[32rem]:col-start-2 @min-[32rem]:row-start-1 @min-[32rem]:self-center @min-[32rem]:flex-row-reverse' : ''}">
			{@render actions()}
		</div>
	</div>
</section>

<ConfirmDialog
	bind:open={declineOpen}
	description={m.dashboard_declineConfirm({ band: fanfare.name })}
	confirmLabel={m.dashboard_decline()}
	onConfirm={decline}
/>
