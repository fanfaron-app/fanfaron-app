<script lang="ts">
import { Crown } from '@lucide/svelte';
import { createMutation } from '@tanstack/svelte-query';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import BoardDuties from '#lib/components/BoardDuties.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { formatDayMonth } from '#lib/format.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { blockedOffline, offlineGuard } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { followUp, qk, queryClient } from '#lib/query.ts';
import { auth, type BoardInvitation, type Fanfare } from '#lib/stores/auth.ts';
import { coarsePointer } from '#lib/stores/device.ts';
import { toaster } from '#lib/toast.ts';

interface Props {
    /** A band the account is in, with the board's invitation. */
    fanfare: Fanfare;
    invitation: BoardInvitation;
    /** The level of the band's name. */
    headingLevel?: 1 | 2 | 3;
}

const { fanfare, invitation, headingLevel = 2 }: Props = $props();

const uid = $props.id();
let error = $state('');

/** After an answer: the account's bands, and the band's roster, change. */
async function refresh() {
    queryClient.invalidateQueries({ queryKey: qk.musicians(fanfare.slug) });
    queryClient.invalidateQueries({ queryKey: qk.fanfare(fanfare.slug) });
    await followUp(auth.check(true));
}

const acceptMutation = createMutation(() => ({
    mutationFn: () =>
        writeJson('POST', `/api/fanfare/${fanfare.slug}/invitations/accept`, {
            role: 'BOARD',
        }),
    onSuccess: async () => {
        toaster.success({ description: m.boardInvitation_joined() });
        await refresh();
    },
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.dashboard_failedToAccept);
    },
}));

// Turning the board down keeps the member where they are, and the board may
// ask again: no confirmation.
const declineMutation = createMutation(() => ({
    mutationFn: () =>
        writeJson('POST', `/api/fanfare/${fanfare.slug}/invitations/decline`),
    onSuccess: async () => {
        toaster.success({ description: m.boardInvitation_declined() });
        await refresh();
    },
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.dashboard_failedToDecline);
    },
}));

const busy = $derived(acceptMutation.isPending || declineMutation.isPending);

function accept() {
    if (blockedOffline()) return;
    error = '';
    acceptMutation.mutate();
}

function decline() {
    if (blockedOffline()) return;
    error = '';
    declineMutation.mutate();
}
</script>

<section class="card preset-outlined-warning-500 p-5 space-y-5 @container" aria-labelledby="{uid}-name">
	<div class="flex items-center gap-4">
		<BandAvatar logo={fanfare.logo} name={fanfare.name} size={56} />
		<div class="min-w-0 grow space-y-1">
			<svelte:element this={`h${headingLevel}`} id="{uid}-name" class="text-xl font-semibold wrap-anywhere">{fanfare.name}</svelte:element>
			<span class="badge preset-tonal-warning gap-1.5">
				<Crown size={14} aria-hidden="true" />
				{m.dashboard_boardInvite()}
			</span>
			<p class="text-sm text-surface-600-400">
				{m.dashboard_validUntil({ date: formatDayMonth(invitation.expires_at) })}
			</p>
		</div>
	</div>

	<BoardDuties invitedBy={invitation.invited_by_name} />

	{#if error}
		<p class="text-sm text-error-600-400" role="alert">{error}</p>
	{/if}

	<!-- Stacked in a narrow card with the main action on top; one row in a
	     wider one with it on the right, as on the invitation card. The card's
	     width decides: the detail pane keeps it narrow on a wide screen. -->
	<div class="flex flex-col gap-2 @min-[28rem]:flex-row-reverse @min-[28rem]:justify-start">
		<button
			use:offlineGuard
			type="button"
			class="btn preset-filled-primary-500 {$coarsePointer ? 'h-12' : ''}"
			disabled={busy}
			onclick={accept}
		>
			{acceptMutation.isPending ? m.join_joining() : m.dashboard_joinBoard()}
		</button>
		<button
			use:offlineGuard
			type="button"
			class="btn hover:preset-tonal text-primary-800-200 {$coarsePointer ? 'h-12' : ''}"
			disabled={busy}
			onclick={decline}
		>
			{m.dashboard_decline()}
		</button>
	</div>
</section>
