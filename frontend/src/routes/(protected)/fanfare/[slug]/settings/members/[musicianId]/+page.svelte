<script lang="ts">
import { Crown, ReceiptEuro } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import Avatar from '#lib/components/Avatar.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import InstrumentPickerField from '#lib/components/InstrumentPickerField.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import MemberBadge from '#lib/components/MemberBadge.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import SegmentedChoice from '#lib/components/SegmentedChoice.svelte';
import SkeletonList from '#lib/components/SkeletonList.svelte';
import ZoomableAvatar from '#lib/components/ZoomableAvatar.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { displayLocale, formatDayMonth } from '#lib/format.ts';
import { dietLabel, garmentLabel } from '#lib/logistics.ts';
import { memberName, roleLabel } from '#lib/members.ts';
import { refreshMembership } from '#lib/membership.ts';
import {
    type MusicianUpdate,
    updateMusicianOptions,
} from '#lib/mutations/musicians.ts';
import { writeDelete, writeJson } from '#lib/mutations/write.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { formatPhone } from '#lib/phone.ts';
import type { InstrumentInfo, MusicianItem } from '#lib/queries/musicians.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import { apiQuery, family, followUp, qk, queryClient } from '#lib/query.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { toaster } from '#lib/toast.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';
import type { PageData } from './$types';

interface Props {
    data: PageData;
    /** Shown beside the routed card during a swipe: read only. */
    preview?: boolean;
    /** A swipe has committed to this preview: declare the header now, so the
     *  header shows the card sliding in rather than the one leaving. */
    committed?: boolean;
    /** The musician of a preview. The routed card reads it from the URL. */
    musicianId?: string;
}

let { data, preview = false, committed = false, musicianId }: Props = $props();

const ROLES = ['MEMBER', 'BOARD', 'GUEST'] as const;
// What an invitation may offer: a guest is not invited.
const OFFERS = ['MEMBER', 'BOARD'] as const;
// What a musician off the board may set on their own card: the board seat is
// handed out, never taken.
const OWN_ROLES = ['MEMBER', 'GUEST'] as const;

const slug = $derived(data.fanfare.slug);
const id = $derived(musicianId ?? (page.params.musicianId as string));
const listHref = $derived(`/fanfare/${slug}/settings/members`);
const isBoard = $derived(data.musician.is_board);
// The musicians of a demo band are made up: the seat is given at once there.
const isDemo = $derived(!!$userFanfares.find((f) => f.slug === slug)?.is_demo);

// Same query key as the master list, so the two share one cache entry and an
// optimistic setQueryData below updates both without a refetch.
const query = createQuery(() => musiciansOptions(slug));
const list = $derived(query.data ?? []);
const musician = $derived(list.find((mu) => mu.id === id) ?? null);
const displayName = $derived(
    musician ? memberName(musician) : m.musicians_newUser(),
);
const boardCount = $derived(
    list.filter((mu) => !mu.is_pending && !mu.has_left && mu.is_board).length,
);

/** Optimistically replace a musician in the shared cache. */
function upsert(updated: MusicianItem) {
    queryClient.setQueryData(musiciansOptions(slug).queryKey, (old) =>
        (old ?? []).map((mu) => (mu.id === updated.id ? updated : mu)),
    );
}
/** Optimistically drop a musician (cancelled invitation) from the cache. */
function drop(mid: string) {
    queryClient.setQueryData(musiciansOptions(slug).queryKey, (old) =>
        (old ?? []).filter((mu) => mu.id !== mid),
    );
}
// Leaving settles nothing the band owes, and once somebody is off the roster
// their contact details go with the membership — so the removal dialog says how
// many claims are still waiting. The list endpoint carries no total, hence the
// count of what comes back: nobody holds a hundred pending claims.
const pendingClaims = createQuery(() => ({
    queryKey: qk.expenses(slug, { musicianId: id, status: 'PENDING' }),
    queryFn: () =>
        apiQuery<{ items: unknown[] }>(
            `/api/fanfare/${slug}/expenses?status=PENDING&musician_id=${id}&limit=100`,
        ),
    enabled: isBoard && !preview,
}));
const pendingClaimCount = $derived(pendingClaims.data?.items?.length ?? 0);

// A band must keep at least one board member: the sole board member can't
// switch themselves off (backend enforces it too).
const isLastBoard = $derived(!!musician?.is_board && boardCount <= 1);
const joinedLabel = $derived(
    musician
        ? m.musicians_joined({
              date: new Date(musician.created_at).toLocaleDateString(
                  displayLocale(),
              ),
          })
        : '',
);

// The per-musician expense shortcut is navigation, so it lives in the header
// (like the event header), not in the body. primary keeps it on mobile too.
const headerActions: HeaderAction[] = $derived(
    musician && isBoard && !musician.is_pending && !musician.has_left
        ? [
              {
                  icon: ReceiptEuro,
                  label: m.expenses_heading(),
                  href: `/fanfare/${slug}/expenses/by-musician/${musician.id}`,
                  primary: true,
                  offlineSafe: true,
              },
          ]
        : [],
);

const uid = $props.id();
let error = $state('');

// The band context carries the signed-in member's own role and instrument, so
// a change to one's own row invalidates it.
const selfInvalidates = $derived(
    musician?.id === data.musician.id ? [qk.fanfare(slug)] : [],
);
// The instruments list counts the musicians of each instrument.
const instrumentInvalidates = $derived([
    ...selfInvalidates,
    qk.instruments(slug),
]);

// Optimistic: the segmented control should feel instant, so move the shared
// cache entry in onMutate and restore the snapshot if the request fails. Both
// guards live server-side (last board member, last musician), so a rejected
// move has to roll the segment back. `scope` serialises mutations on this
// membership so two PATCHes are never in flight at once.
const roleMutation = createMutation(() => ({
    ...updateMusicianOptions(slug, id),
    scope: { id: `musician-${id}` },
    meta: { invalidates: selfInvalidates },
    onMutate: ({ role = '' }: MusicianUpdate) => {
        const snapshot = musician;
        if (snapshot) upsert({ ...snapshot, role, is_board: role === 'BOARD' });
        return { snapshot };
    },
    onSuccess: (updated: MusicianItem) => {
        upsert(updated);
        // One's own role: the shell and this page read it from the account.
        if (updated.id === data.musician.id) followUp(refreshMembership());
    },
    onError: (err: Error, _value, context) => {
        if (context?.snapshot) upsert(context.snapshot);
        error = writeErrorMessage(err, m.musicians_failedToUpdate);
    },
}));

const instrumentMutation = createMutation(() => ({
    ...updateMusicianOptions(
        slug,
        musician?.id === data.musician.id ? 'me' : id,
    ),
    scope: { id: `musician-${id}` },
    meta: { invalidates: instrumentInvalidates },
    // Optimistic, as the role: the field shows the new instrument at once.
    onMutate: ({ primary_instrument_id }: MusicianUpdate) => {
        const snapshot = musician;
        const instrument = (data.instruments as InstrumentInfo[]).find(
            (i) => i.id === primary_instrument_id,
        );
        if (snapshot) {
            upsert({ ...snapshot, primary_instrument: instrument ?? null });
        }
        return { snapshot };
    },
    onSuccess: (updated: MusicianItem) => upsert(updated),
    onError: (err: Error, _value, context) => {
        if (context?.snapshot) upsert(context.snapshot);
        error = writeErrorMessage(err, m.musicians_failedToUpdateInstrument);
    },
}));

// The musician is passed to mutate: the card may show another one by the time
// the request ends, after a swipe.
const cancelMutation = createMutation(() => ({
    scope: { id: `musician-${id}` },
    mutationFn: (mid: string) =>
        writeDelete(`/api/fanfare/${slug}/invitations/${mid}`),
    onSuccess: (_result, mid: string) => {
        drop(mid);
        if (id === mid) goto(listHref);
    },
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.musicians_failedToCancelInvitation);
    },
}));

// The role an invitation offers. The answer carries the date the invitation
// lapses, which a board seat may bring closer.
const offerMutation = createMutation(() => ({
    scope: { id: `musician-${id}` },
    mutationFn: ({ mid, role }: { mid: string; role: 'MEMBER' | 'BOARD' }) =>
        writeJson<MusicianItem>(
            'PATCH',
            `/api/fanfare/${slug}/invitations/${mid}`,
            { role },
        ),
    onSuccess: (updated: MusicianItem) => upsert(updated),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.musicians_failedToUpdate);
        // Answered or lapsed meanwhile: show the list as it stands.
        queryClient.invalidateQueries({
            queryKey: musiciansOptions(slug).queryKey,
        });
    },
}));

const removeMutation = createMutation(() => ({
    scope: { id: `musician-${id}` },
    mutationFn: (mid: string) =>
        writeDelete(`/api/fanfare/${slug}/musicians/${mid}`),
    // Removing a musician takes their answers to the events to come: the
    // event lists, details and the feed's upcoming events count them no more.
    meta: {
        invalidates: [family('events'), family('event'), family('activity')],
    },
    onSuccess: (_result, mid: string) => {
        drop(mid);
        if (id === mid) goto(listHref);
    },
}));

// Board, for a musician off it, invites them: their role stays as it is until
// they accept, so nothing moves before the answer comes back.
const boardInviteMutation = createMutation(() => ({
    ...updateMusicianOptions(slug, id),
    scope: { id: `musician-${id}` },
    onSuccess: (updated: MusicianItem) => {
        upsert(updated);
        toaster.success({
            description: m.musicians_boardInvitationSent({
                name: memberName(updated),
            }),
        });
    },
}));

// The musician and their invitation are passed to mutate, as for the
// cancellation above.
const withdrawMutation = createMutation(() => ({
    scope: { id: `musician-${id}` },
    mutationFn: ({
        invitationId,
    }: {
        musicianId: string;
        invitationId: string;
    }) => writeDelete(`/api/fanfare/${slug}/invitations/${invitationId}`),
    onSuccess: (_result, { musicianId: mid }) => {
        const current = list.find((mu) => mu.id === mid);
        if (current) upsert({ ...current, board_invitation: null });
    },
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.musicians_failedToCancelInvitation);
        // Answered or lapsed meanwhile: show the list as it stands.
        queryClient.invalidateQueries({
            queryKey: musiciansOptions(slug).queryKey,
        });
    },
}));

const busy = $derived(
    roleMutation.isPending ||
        instrumentMutation.isPending ||
        offerMutation.isPending ||
        cancelMutation.isPending ||
        removeMutation.isPending ||
        boardInviteMutation.isPending ||
        withdrawMutation.isPending,
);

let showRemoveDialog = $state(false);
// Asked before inviting someone onto the board.
let showBoardInviteDialog = $state(false);
// The role a board member picked for themselves off the board, held until
// they confirm: only another board member can give the seat back.
let leavingBoardFor = $state<string | null>(null);

// A swipe keeps this page and changes the musician: what was said or opened
// about the last one goes.
$effect.pre(() => {
    void id;
    error = '';
    showRemoveDialog = false;
    showBoardInviteDialog = false;
    leavingBoardFor = null;
});

function updateRole(newRole: string) {
    if (!musician || musician.role === newRole) return;
    if (blockedOffline()) return;
    if (musician.id === data.musician.id && musician.role === 'BOARD') {
        leavingBoardFor = newRole;
        return;
    }
    if (newRole === 'BOARD' && !isDemo) {
        // Already invited: touching Board again changes nothing.
        if (!musician.board_invitation) showBoardInviteDialog = true;
        return;
    }
    error = '';
    roleMutation.mutate({ role: newRole });
}

/** Invite the musician shown onto the board, as confirmed. Resolves to why it
 *  failed, for the dialog. */
async function confirmBoardInvite(): Promise<string | undefined> {
    if (!musician || blockedOffline()) return;
    error = '';
    try {
        await boardInviteMutation.mutateAsync({ role: 'BOARD' });
    } catch (err) {
        return writeErrorMessage(err, m.musicians_failedToUpdate);
    }
}

/** Withdraw the board's invitation to the musician shown. */
function withdrawBoardInvitation() {
    if (!musician?.board_invitation || blockedOffline()) return;
    error = '';
    withdrawMutation.mutate({
        musicianId: musician.id,
        invitationId: musician.board_invitation.id,
    });
}

/** Step down from the board, as confirmed. */
function confirmLeaveBoard() {
    const role = leavingBoardFor;
    leavingBoardFor = null;
    if (!role || blockedOffline()) return;
    error = '';
    roleMutation.mutate({ role });
}

// A musician off the board sets their own role through their own route.
const ownRoleMutation = createMutation(() => ({
    ...updateMusicianOptions(slug, 'me'),
    scope: { id: `musician-${id}` },
    meta: { invalidates: [qk.fanfare(slug)] },
    onMutate: ({ role = '' }: MusicianUpdate) => {
        const snapshot = musician;
        if (snapshot) upsert({ ...snapshot, role });
        return { snapshot };
    },
    onSuccess: (updated: MusicianItem) => {
        upsert(updated);
        followUp(refreshMembership());
    },
    onError: (err: Error, _value, context) => {
        if (context?.snapshot) upsert(context.snapshot);
        error = writeErrorMessage(err, m.musicians_failedToUpdate);
    },
}));

/** Step off the line-up, or come back to it, from one's own card. */
function updateOwnRole(role: string) {
    if (!musician || musician.role === role || ownRoleMutation.isPending)
        return;
    if (blockedOffline()) return;
    error = '';
    ownRoleMutation.mutate({ role });
}

function updateInstrument(instrumentId: string | null) {
    if (!musician) return;
    if (blockedOffline()) return;
    error = '';
    instrumentMutation.mutate({ primary_instrument_id: instrumentId });
}

/** Offer another role in the invitation shown. */
function changeOffer(role: 'MEMBER' | 'BOARD') {
    if (!musician || musician.role === role) return;
    if (blockedOffline()) return;
    error = '';
    offerMutation.mutate({ mid: musician.id, role });
}

function cancelInvitation() {
    if (!musician) return;
    if (blockedOffline()) return;
    error = '';
    cancelMutation.mutate(musician.id);
}

/** Remove the musician shown from the band. Resolves to why it failed, for
 *  the dialog. */
async function removeMusician(): Promise<string | undefined> {
    if (!musician) return;
    if (blockedOffline()) return;
    error = '';
    try {
        await removeMutation.mutateAsync(musician.id);
    } catch (err) {
        return writeErrorMessage(err, m.musicians_failedToRemove);
    }
}
</script>

<svelte:head>
	{#if !preview}
		<title>{musician ? displayName : m.fanfare_navMembers()} - {data.fanfare.name} - Fanfaron</title>
	{/if}
</svelte:head>

{#if !preview || committed}
	<PageHeader title={musician ? displayName : m.fanfare_navMembers()} actions={headerActions} backHref={listHref} />
{/if}

{#if error}
	<div class="card preset-filled-error-500 p-3 text-sm mb-4" role="alert">{error}</div>
{/if}

{#if !musician}
	{#if query.isPending}
		<SkeletonList count={1} lines={3} />
	{:else if query.isError}
		<!-- Not "not found": the roster never arrived, so this says nothing about
		     whether the musician exists. -->
		<LoadFailure retry={() => query.refetch()} compact />
	{:else}
		<p class="text-surface-500 text-sm py-6 text-center">{m.musicians_notFound()}</p>
	{/if}
{:else}
	<section class="space-y-6">
		<!-- Identity -->
		<div class="flex items-center gap-4">
			{#if musician.avatar}
				<ZoomableAvatar avatar={musician.avatar} name={displayName} size="md" />
			{:else}
				<Avatar avatar={null} name={displayName} size="md" />
			{/if}
			<div class="min-w-0">
				<div class="flex items-center gap-2 flex-wrap">
					<h2 class="text-xl font-bold">{displayName}</h2>
					<MemberBadge left={musician.has_left} board={musician.is_board} guest={musician.role === 'GUEST'} />
				</div>
				{#if !musician.is_pending && !musician.has_left}
					<p class="text-sm text-surface-500">{joinedLabel}</p>
				{/if}
			</div>
		</div>

		<!-- Contacts -->
		{#if musician.email || musician.phone}
			<div class="space-y-1 text-sm">
				{#if musician.email}
					<a href="mailto:{musician.email}" class="flex items-center pointer-coarse:min-h-12 text-surface-600-400 hover:text-primary-800-200">{musician.email}</a>
				{/if}
				{#if musician.phone}
					<a href="sms:{musician.phone}" class="flex items-center pointer-coarse:min-h-12 text-surface-600-400 hover:text-primary-800-200">{formatPhone(musician.phone)}</a>
				{/if}
			</div>
		{/if}

		<!-- What the band orders and cooks for them. The server has already
		     decided whether this reader may see it, so the values being there at
		     all is the permission: no role test here. -->
		{#if musician.garment_cut || musician.garment_size || musician.diet}
			<div class="grid grid-cols-2 gap-3 text-sm">
				{#if musician.garment_cut || musician.garment_size}
					<div>
						<span class="block text-xs font-medium text-surface-500">{m.musicians_garment()}</span>
						<span>{garmentLabel(musician.garment_cut, musician.garment_size)}</span>
					</div>
				{/if}
				{#if musician.diet}
					<div>
						<span class="block text-xs font-medium text-surface-500">{m.musicians_diet()}</span>
						<span>{dietLabel(musician.diet)}</span>
					</div>
				{/if}
			</div>
		{/if}

		<!-- Board management -->
		{#if isBoard && !musician.has_left}
			{#if musician.is_pending}
				<div class="border-t border-surface-200-800 pt-6 space-y-4">
					<div class="space-y-1 text-sm">
						<p>
							{musician.invited_by_name
								? m.musicians_sentOnBy({ date: formatDayMonth(musician.created_at), name: musician.invited_by_name })
								: m.musicians_sentOn({ date: formatDayMonth(musician.created_at) })}
						</p>
						<p class="text-surface-500">
							{musician.invitation_expires_at
								? m.musicians_awaitingUntil({ date: formatDayMonth(musician.invitation_expires_at) })
								: m.musicians_awaitingResponse()}
						</p>
					</div>
					<!-- The same control as a member's role, for the role offered.
					     The person sees the new role on their invitation. -->
					<fieldset class="space-y-1">
						<legend id="{uid}-offer" class="text-xs font-medium text-surface-500 mb-1">{m.musicians_offeredRole()}</legend>
						{#key musician.id}
							<SegmentedChoice
								manual
								labelledby="{uid}-offer"
								options={OFFERS.map((option) => ({
									value: option,
									label: roleLabel(option),
									icon: option === 'BOARD' ? Crown : undefined,
								}))}
								value={musician.role === 'BOARD' ? 'BOARD' : musician.role === 'MEMBER' ? 'MEMBER' : null}
								onchange={(role) => { if (!busy) changeOffer(role); }}
							/>
						{/key}
						<p class="text-xs text-surface-500">{m.musicians_offeredRoleHint()}</p>
					</fieldset>
					<button
						type="button"
						class="btn preset-outlined-error-500 w-full"
						disabled={busy}
						onclick={cancelInvitation}
					>
						{m.musicians_cancelInvitation()}
					</button>
				</div>
			{:else}
				<div class="border-t border-surface-200-800 pt-6 space-y-4">
					<InstrumentPickerField
						label={m.musicians_instrument()}
						instruments={data.instruments}
						value={musician.primary_instrument?.id ?? ''}
						onpick={(instrumentId) => updateInstrument(instrumentId || null)}
						disabled={cancelMutation.isPending || removeMutation.isPending}
					/>
					<!-- The three roles are exclusive, so they share one control:
					     two widgets that silently corrected each other was the
					     confusing part. The last board member cannot step down. -->
					<fieldset class="space-y-1">
						<legend id="{uid}-role" class="text-xs font-medium text-surface-500 mb-1">{m.musicians_roleLabel()}</legend>
						<!-- Manual: the arrows move the focus and Space or Enter changes
						     the role, so an arrow meant to scroll cannot promote anyone.
						     A choice made while the last one saves is ignored rather than
						     disabling the options, which would drop the keyboard focus. -->
						<!-- New buttons for each musician: after a swipe, the reused ones
						     would fade from the last musician's role (transition-colors),
						     and the old role would show for a moment. A click keeps them,
						     and their transition. -->
						{#key musician.id}
							<SegmentedChoice
								manual
								labelledby="{uid}-role"
								options={ROLES.map((option) => ({
									value: option,
									label: roleLabel(option),
									disabled: isLastBoard && musician.role === 'BOARD' && option !== 'BOARD',
								}))}
								value={musician.role}
								onchange={(role) => { if (!busy) updateRole(role); }}
							/>
						{/key}
						<p class="text-xs text-surface-500">
							{#if isLastBoard && musician.role === 'BOARD'}
								{m.musicians_boardLastHint()}
							{:else if musician.role === 'GUEST'}
								{m.musicians_guestExplainer()}
							{:else}
								{m.musicians_boardHint()}
							{/if}
						</p>
					</fieldset>
					<!-- The control stays on the role held: the seat is taken
					     when the musician accepts. -->
					{#if musician.board_invitation}
						{@const invitation = musician.board_invitation}
						<div class="flex items-center gap-3 rounded-lg bg-warning-500/15 p-3 text-sm">
							<Crown size={20} class="shrink-0 text-warning-800-200" aria-hidden="true" />
							<div class="min-w-0 flex-1">
								<p class="font-semibold">{m.dashboard_boardInvite()}</p>
								<p class="text-xs text-surface-600-400">
									{invitation.invited_by_name
										? m.musicians_sentOnBy({ date: formatDayMonth(invitation.invited_at), name: invitation.invited_by_name })
										: m.musicians_sentOn({ date: formatDayMonth(invitation.invited_at) })}
								</p>
								<p class="text-xs text-surface-600-400">{m.musicians_awaitingUntil({ date: formatDayMonth(invitation.expires_at) })}</p>
							</div>
							<button type="button" class="btn preset-tonal shrink-0" disabled={busy} onclick={withdrawBoardInvitation}>
								{m.musicians_withdrawBoardInvitation()}
							</button>
						</div>
					{/if}

					<!-- Last, and outlined: taking somebody off the band is rare
					     next to setting an instrument or a role. -->
					{#if musician.id !== data.musician.id}
						<div class="border-t border-surface-200-800 pt-4">
							<button
								type="button"
								class="btn preset-outlined-error-500 w-full"
								disabled={busy}
								onclick={() => (showRemoveDialog = true)}
							>
								{m.musicians_remove()}
							</button>
						</div>
					{/if}
				</div>
			{/if}
		{:else if musician.id === data.musician.id && !musician.has_left && !musician.is_pending}
			<!-- Off the board, a musician steps off the line-up or back on their
			     own, as on the membership page. -->
			<fieldset class="border-t border-surface-200-800 pt-6 space-y-1">
				<legend id="{uid}-own-role" class="text-xs font-medium text-surface-500 mb-1">{m.musicians_roleLabel()}</legend>
				<SegmentedChoice
					manual
					labelledby="{uid}-own-role"
					options={OWN_ROLES.map((option) => ({ value: option, label: roleLabel(option) }))}
					value={musician.role}
					onchange={updateOwnRole}
				/>
				<p class="text-xs text-surface-500">{m.musicians_guestExplainer()}</p>
			</fieldset>
		{/if}
	</section>
{/if}

{#if !preview}
<ConfirmDialog
	bind:open={showRemoveDialog}
	description={m.musicians_removeConfirm()}
	warning={pendingClaimCount > 0
		? m.musicians_removePendingExpenses({ count: pendingClaimCount })
		: undefined}
	confirmLabel={m.musicians_remove()}
	onConfirm={removeMusician}
/>
<ConfirmDialog
	bind:open={showBoardInviteDialog}
	title={m.musicians_inviteToBoardTitle({ name: displayName })}
	description={m.musicians_inviteToBoardText({ name: displayName })}
	confirmLabel={m.musicians_inviteToBoard()}
	onConfirm={confirmBoardInvite}
/>
<ConfirmDialog
	open={leavingBoardFor !== null}
	description={m.bandPreferences_leaveBoardConfirm()}
	confirmLabel={leavingBoardFor === 'GUEST' ? m.musicians_becomeGuest() : m.bandPreferences_leaveBoard()}
	confirmClass="btn preset-filled-warning-500"
	onConfirm={confirmLeaveBoard}
	onCancel={() => (leavingBoardFor = null)}
/>
{/if}
