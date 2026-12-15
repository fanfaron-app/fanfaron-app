<script lang="ts">
import { ChevronRight, Crown, TriangleAlert } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import { get } from 'svelte/store';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { memberName } from '#lib/members.ts';
import { refreshMembership } from '#lib/membership.ts';
import { updateMusicianOptions } from '#lib/mutations/musicians.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { homeHref } from '#lib/nav.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { musiciansOptions } from '#lib/queries/musicians.ts';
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

// The board's invitation to this member, answered from the feed.
const boardInvitation = $derived(
    $userFanfares.find((f) => f.slug === slug)?.board_invitation ?? null,
);

// The last board member leaves the board once somebody else joins it: the
// roster says who is on it, and who was invited onto it.
const roster = createQuery(() => ({
    ...musiciansOptions(slug),
    enabled: data.musician.is_board,
}));
const lastBoard = $derived(
    data.musician.is_board &&
        !!roster.data &&
        roster.data.filter(
            (mu) => mu.is_board && !mu.has_left && !mu.is_pending,
        ).length <= 1,
);
const invitedToBoard = $derived(
    (roster.data ?? []).filter((mu) => mu.board_invitation).map(memberName),
);
const handover = $derived(
    invitedToBoard.length === 0
        ? m.membership_lastBoardInviteFirst()
        : invitedToBoard.length === 1
          ? m.membership_lastBoardWaitingOne({ name: invitedToBoard[0] })
          : m.membership_lastBoardWaitingMany({ count: invitedToBoard.length }),
);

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
}));

const leaveBoardMutation = createMutation(() => ({
    ...updateMusicianOptions(slug, data.musician.id),
    meta: { invalidates: ownInvalidates },
    onSuccess: () =>
        followUp(
            refreshMembership().then(() => goto(`/fanfare/${slug}/events`)),
        ),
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
}));

/** Step off the band's line-up, or come back to it. */
function setOwnRole(role: 'MEMBER' | 'GUEST') {
    if (blockedOffline()) return;
    error = '';
    roleMutation.mutate(
        { role },
        {
            onError: (err: Error) => {
                error = writeErrorMessage(err, m.musicians_failedToUpdate);
            },
        },
    );
}

/** Step off the line-up from the board, as confirmed. Resolves to why it
 *  failed, for the dialog. */
async function becomeGuestFromBoard(): Promise<string | undefined> {
    if (blockedOffline()) return;
    error = '';
    try {
        await roleMutation.mutateAsync({ role: 'GUEST' });
    } catch (err) {
        return writeErrorMessage(err, m.musicians_failedToUpdate);
    }
}

/** Leave the band; return to the home feed afterwards. Resolves to why it
 *  failed, for the dialog. */
async function leaveBand(): Promise<string | undefined> {
    if (blockedOffline()) return;
    error = '';
    try {
        await leaveMutation.mutateAsync();
    } catch (err) {
        return writeErrorMessage(err, m.musicians_failedToLeave);
    }
}

/** Step down from the board while staying a member. Resolves to why it
 *  failed, for the dialog. */
async function leaveBoard(): Promise<string | undefined> {
    if (blockedOffline()) return;
    error = '';
    try {
        await leaveBoardMutation.mutateAsync({ role: 'MEMBER' });
    } catch (err) {
        return writeErrorMessage(err, m.musicians_failedToUpdate);
    }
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

	{#if boardInvitation}
		<!-- The invitation is answered where the feed shows it. -->
		<a
			href="/fanfare/{slug}/activity/invitation/{slug}"
			class="relative flex items-center gap-3 rounded-lg border-2 border-warning-500/40 bg-warning-500/20 px-3 py-2.5 row-press hover:bg-warning-500/30"
		>
			<Crown size={20} class="shrink-0 text-warning-800-200" aria-hidden="true" />
			<span class="min-w-0 flex-1">
				<span class="block text-sm font-semibold">{m.dashboard_boardInvite()}</span>
				<span class="block text-xs text-warning-800-200">{m.activity_invitationHint()}</span>
			</span>
			<ChevronRight size={20} class="shrink-0" aria-hidden="true" />
		</a>
	{/if}

	{#if lastBoard}
		<!-- What to do, rather than buttons the server would refuse. -->
		<div class="space-y-3">
			<div class="flex gap-3 rounded-lg bg-warning-500/15 p-3 text-sm">
				<TriangleAlert size={20} class="shrink-0 text-warning-800-200" aria-hidden="true" />
				<p>{m.membership_lastBoard()} {handover}</p>
			</div>
			{#if invitedToBoard.length === 0}
				<a href="/fanfare/{slug}/settings/members" class="btn preset-tonal w-full">{m.membership_pickMusician()}</a>
			{/if}
		</div>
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
			disabled={roleMutation.isPending || lastBoard}
		>
			{roleMutation.isPending ? m.common_loading() : isGuest ? m.musicians_rejoinRoster() : m.musicians_becomeGuest()}
		</button>
	</div>

	<!-- Leaving actions; the warning-500 titles and buttons carry the caution cue. -->
	<div class="space-y-6">
		{#if data.musician.is_board}
			<div class="space-y-3">
				<h3 class="text-sm font-semibold text-warning-600-400">{m.bandPreferences_leaveBoard()}</h3>
				<p class="text-sm text-surface-500">
					{lastBoard ? m.musicians_boardLastHint() : m.bandPreferences_leaveBoardHint()}
				</p>
				<button
					type="button"
					class="btn preset-filled-warning-500 w-full"
					onclick={() => { showLeaveBoardDialog = true; }}
					disabled={leaveBoardMutation.isPending || lastBoard}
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
				disabled={leaveMutation.isPending || lastBoard}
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
	onConfirm={becomeGuestFromBoard}
/>
