<script lang="ts">
import { createMutation, createQuery } from '@tanstack/svelte-query';
import { get } from 'svelte/store';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { refreshMembership } from '#lib/membership.ts';
import { updateMusicianOptions } from '#lib/mutations/musicians.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { homeHref } from '#lib/nav.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { apiQuery, followUp, qk } from '#lib/query.ts';
import { auth, userFanfares } from '#lib/stores/auth.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const { data } = $props();

const slug = $derived(page.params.slug as string);

let error = $state('');
let showLeaveBandDialog = $state(false);
let showLeaveBoardDialog = $state(false);
// A board member who becomes a guest leaves the board too: they confirm first.
let showGuestFromBoardDialog = $state(false);

const isGuest = $derived(data.musician.role === 'GUEST');

// Leaving does not settle what the band owes, and the roster stops carrying the
// way to reach somebody who left — so say what is still waiting before they go.
// The musician filter matters for a board member, who would otherwise be counting
// the whole band's pending claims rather than their own.
const pendingClaims = createQuery(() => ({
    queryKey: qk.expenses(data.fanfare.slug, {
        musicianId: data.musician.id,
        status: 'PENDING',
    }),
    queryFn: () =>
        apiQuery<{ items: unknown[] }>(
            `/api/fanfare/${slug}/expenses?status=PENDING&musician_id=${data.musician.id}&limit=100`,
        ),
}));
const pendingClaimCount = $derived(pendingClaims.data?.items?.length ?? 0);

// One's own place in the band: the band context and the roster carry it.
const ownInvalidates = $derived([qk.fanfare(slug), qk.musicians(slug)]);

const roleMutation = createMutation(() => ({
    ...updateMusicianOptions(slug, 'me'),
    meta: { invalidates: ownInvalidates },
    onSuccess: () => followUp(refreshMembership()),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.musicians_failedToUpdate);
    },
}));

const leaveBoardMutation = createMutation(() => ({
    ...updateMusicianOptions(slug, data.musician.id),
    meta: { invalidates: ownInvalidates },
    onSuccess: () =>
        followUp(
            refreshMembership().then(() => goto(`/fanfare/${slug}/events`)),
        ),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.musicians_failedToUpdate);
    },
}));

const leaveMutation = createMutation(() => ({
    mutationFn: () => writeJson('POST', `/api/fanfare/${slug}/leave`),
    onSuccess: () =>
        followUp(
            auth
                .check(true)
                .then(() =>
                    goto(
                        homeHref(
                            get(userFanfares).filter((f) => !f.is_pending),
                        ),
                    ),
                ),
        ),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.musicians_failedToLeave);
    },
}));

/** Step off the band's line-up, or come back to it. */
function setOwnRole(role: 'MEMBER' | 'GUEST') {
    if (blockedOffline()) return;
    error = '';
    roleMutation.mutate({ role });
}

/** Leave the band; return to the home feed afterwards. */
function leaveBand() {
    if (blockedOffline()) return;
    error = '';
    leaveMutation.mutate();
}

/** Step down from the board while staying a member. */
function leaveBoard() {
    if (blockedOffline()) return;
    error = '';
    leaveBoardMutation.mutate({ role: 'MEMBER' });
}
</script>

<svelte:head>
	<title>{m.settings_membership()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<PageHeader title={m.settings_membership()} backHref={`/fanfare/${slug}/settings`} />

<section class="space-y-6">
	{#if error}
		<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
	{/if}

	<!-- Stepping off the line-up is reversible, so it stays in the neutral tone
	     the leaving actions below deliberately drop. -->
	<div class="space-y-3">
		<h3 class="text-sm font-semibold">{isGuest ? m.musicians_rejoinRoster() : m.musicians_becomeGuest()}</h3>
		<p class="text-sm text-surface-500">{m.musicians_guestExplainer()}</p>
		<button
			type="button"
			class="btn preset-tonal w-full"
			onclick={() => {
				if (!isGuest && data.musician.is_board) showGuestFromBoardDialog = true;
				else setOwnRole(isGuest ? 'MEMBER' : 'GUEST');
			}}
			disabled={roleMutation.isPending}
		>
			{roleMutation.isPending ? m.common_loading() : isGuest ? m.musicians_rejoinRoster() : m.musicians_becomeGuest()}
		</button>
	</div>

	<!-- Leaving actions; the warning-500 titles and buttons carry the caution cue. -->
	<div class="space-y-6">
		{#if data.musician.is_board}
			<div class="space-y-3">
				<h3 class="text-sm font-semibold text-warning-600-400">{m.bandPreferences_leaveBoard()}</h3>
				<p class="text-sm text-surface-500">{m.bandPreferences_leaveBoardHint()}</p>
				<button
					type="button"
					class="btn preset-filled-warning-500 w-full"
					onclick={() => { showLeaveBoardDialog = true; }}
					disabled={leaveBoardMutation.isPending}
				>
					{leaveBoardMutation.isPending ? m.common_loading() : m.bandPreferences_leaveBoard()}
				</button>
			</div>
		{/if}

		<div class="space-y-3">
			<h3 class="text-sm font-semibold text-warning-600-400">{m.musicians_leaveThisBand()}</h3>
			<p class="text-sm text-surface-500">{m.musicians_leaveDescription()}</p>
			<button
				type="button"
				class="btn preset-filled-warning-500 w-full"
				onclick={() => { showLeaveBandDialog = true; }}
				disabled={leaveMutation.isPending}
			>
				{leaveMutation.isPending ? m.musicians_leaving() : m.musicians_leaveBand()}
			</button>
		</div>
	</div>
</section>

<ConfirmDialog
	bind:open={showLeaveBandDialog}
	description={m.musicians_leaveConfirm()}
	warning={pendingClaimCount > 0
		? m.musicians_leavePendingExpenses({ count: pendingClaimCount })
		: undefined}
	confirmLabel={m.musicians_leaveBand()}
	confirmClass="btn preset-filled-warning-500"
	onConfirm={leaveBand}
/>

<ConfirmDialog
	bind:open={showLeaveBoardDialog}
	description={m.bandPreferences_leaveBoardConfirm()}
	confirmLabel={m.bandPreferences_leaveBoard()}
	confirmClass="btn preset-filled-warning-500"
	onConfirm={leaveBoard}
/>

<ConfirmDialog
	bind:open={showGuestFromBoardDialog}
	description={m.bandPreferences_leaveBoardConfirm()}
	confirmLabel={m.musicians_becomeGuest()}
	confirmClass="btn preset-filled-warning-500"
	onConfirm={() => setOwnRole('GUEST')}
/>
