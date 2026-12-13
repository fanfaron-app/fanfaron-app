<script module lang="ts">
// Kept here, out of the card, so that the instrument picked stays picked when
// the card mounts again: the invitation reopened from the feed, or the window
// crossing the breakpoint of the activity page.
const picked: Record<string, string> = $state({});

/** A band's shareable link, opened by someone the band did not invite by
 *  name. */
export interface LinkOffer {
    token: string;
    name: string;
    slug: string;
    logo: string | null;
    instruments: { id: string; kind: string }[];
    /** When the link stops working. Absent from an older server. */
    expiresAt: string | null;
}
</script>

<script lang="ts">
import { Check, Crown } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import BoardDuties from '#lib/components/BoardDuties.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import { refusedWith, writeErrorMessage } from '#lib/errors.ts';
import { formatDayMonth } from '#lib/format.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { blockedOffline, offlineGuard } from '#lib/offline/guard.ts';
import { writeJson } from '#lib/mutations/write.ts';
import * as m from '#lib/paraglide/messages.js';
import { apiQuery, followUp, qk, queryClient } from '#lib/query.ts';
import { auth, type Fanfare } from '#lib/stores/auth.ts';
import { coarsePointer } from '#lib/stores/device.ts';

interface Props {
    /** A personal invitation: the band, as the account's bands list it. */
    fanfare?: Fanfare;
    /** Or a shareable link, when there is no personal invitation. */
    link?: LinkOffer;
    /** A link was followed: the band it joined. */
    onjoined?: (slug: string) => void;
    /** "Not now": nothing is recorded. A link stays valid, and so does a
     *  personal invitation, which beside it can still be declined. Given on
     *  the link page, which has no other way back to the app. */
    ondismiss?: () => void;
    /** The level of the band's name: the page's title, under it, or under a
     *  list heading. */
    headingLevel?: 1 | 2 | 3;
}

interface InvitationPreview {
    instruments: { id: string; kind: string }[];
}

let {
    fanfare,
    link,
    onjoined,
    ondismiss,
    headingLevel = 3,
}: Props = $props();

const uid = $props.id();

// One of the two is given. The band is drawn the same way from either.
const band = $derived(
    fanfare ??
        ({ ...(link as LinkOffer), tagline: null } satisfies Pick<
            Fanfare,
            'name' | 'slug' | 'logo' | 'tagline'
        >),
);
const isBoard = $derived(!!fanfare?.is_board);

const query = createQuery(() => ({
    queryKey: qk.invitation(band.slug),
    queryFn: () =>
        apiQuery<InvitationPreview>(`/api/fanfare/${band.slug}/invitation`),
    // A link brings its instruments along.
    enabled: !!fanfare,
}));

// A preview that failed for good leaves no list: the invitation can still be
// joined, just without the question.
const loading = $derived(!!fanfare && query.isPending);
// Instruments the band refused while this card was open: a link's list
// comes with the page and is not asked again.
let refused = $state<string[]>([]);
const instruments = $derived(
    fanfare
        ? (query.data?.instruments ?? [])
        : (link?.instruments ?? []).filter((i) => !refused.includes(i.id)),
);
// Who invited, and until when the invitation or the link holds: an older
// server sends neither.
const invitedBy = $derived(fanfare?.invited_by_name ?? null);
const validUntil = $derived.by(() => {
    if (fanfare?.invitation_expires_at) {
        return m.dashboard_validUntil({
            date: formatDayMonth(fanfare.invitation_expires_at),
        });
    }
    if (link?.expiresAt) {
        return m.join_viaLink({ date: formatDayMonth(link.expiresAt) });
    }
    return '';
});
// A board seat may be turned down for a member's place, unless the band has
// nobody else to run it.
const mayJoinAsMember = $derived(isBoard && !fanfare?.board_seat_needed);
// Join, Join as a member for a board seat, Decline for a personal invitation
// (a link is not refused), and Not now where the page offers it.
const actionCount = $derived(
    1 + (mayJoinAsMember ? 1 : 0) + (link ? 0 : 1) + (ondismiss ? 1 : 0),
);
// The width from which the actions fit on one row, wide enough for the
// longest labels, in Spanish. Four stay stacked.
const actionRow = $derived(
    {
        1: '@min-[28rem]:flex-row-reverse @min-[28rem]:justify-start',
        2: '@min-[28rem]:flex-row-reverse @min-[28rem]:justify-start',
        3: '@min-[40rem]:flex-row-reverse @min-[40rem]:justify-start',
    }[actionCount] ?? '',
);
// Nothing to pick and nothing to explain: when wide enough, the card fits on
// one line, its two actions beside the name.
const compact = $derived(
    !loading && instruments.length === 0 && !isBoard && actionCount <= 2,
);

let error = $state('');
let declineOpen = $state(false);

/** Pick an instrument, or drop it when it was already picked. */
function togglePick(id: string) {
    picked[band.slug] = picked[band.slug] === id ? '' : id;
}

/** How to join: with the picked instrument, and as a member in place of the
 *  board seat offered, or with the role offered. */
interface Joining {
    instrumentId: string | null;
    asMember: boolean;
}

// The account's bands change: the shell is drawn from them. A link answers
// the band it joined.
const joinMutation = createMutation(() => ({
    mutationFn: ({ instrumentId, asMember }: Joining) =>
        link
            ? writeJson<{ slug: string }>(
                  'POST',
                  `/api/invitations/link/${link.token}/redeem`,
                  { primary_instrument_id: instrumentId },
              )
            : writeJson<{ slug: string }>(
                  'POST',
                  `/api/fanfare/${band.slug}/invitations/accept`,
                  {
                      primary_instrument_id: instrumentId,
                      ...(asMember ? { role: 'MEMBER' } : {}),
                  },
              ),
    onSuccess: async (answer: { slug: string }) => {
        delete picked[band.slug];
        await followUp(auth.check(true));
        if (link) onjoined?.(answer.slug);
    },
    onError: (err: Error) => {
        error = writeErrorMessage(
            err,
            link ? m.join_failed : m.dashboard_failedToAccept,
        );
        if (refusedWith(err, 'invalid_instrument')) {
            // The picked instrument is gone from the band: drop it and show
            // the instruments the band has now.
            if (link && picked[band.slug]) {
                refused = [...refused, picked[band.slug]];
            }
            picked[band.slug] = '';
            queryClient.invalidateQueries({
                queryKey: qk.invitation(band.slug),
            });
        }
        if (
            refusedWith(err, 'board_seat_needed') ||
            refusedWith(err, 'role_not_offered')
        ) {
            // The band's board changed meanwhile: draw the choices it allows
            // now.
            followUp(auth.check(true));
        }
    },
}));

const declineMutation = createMutation(() => ({
    mutationFn: () =>
        writeJson('POST', `/api/fanfare/${band.slug}/invitations/decline`),
    onSuccess: () => followUp(auth.check(true)),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.dashboard_failedToDecline);
    },
}));

const busy = $derived(joinMutation.isPending || declineMutation.isPending);

/** Join the band, with the picked instrument if there is one. */
function join(asMember = false) {
    if (blockedOffline()) return;
    error = '';
    joinMutation.mutate({
        instrumentId: picked[band.slug] || null,
        asMember,
    });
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
		onclick={() => join()}
	>
		{#if joinMutation.isPending && !joinMutation.variables?.asMember}
			{m.join_joining()}
		{:else}
			{isBoard ? m.dashboard_joinBoard() : m.join_submit()}
		{/if}
	</button>
	{#if mayJoinAsMember}
		<button
			use:offlineGuard
			type="button"
			class="btn preset-tonal {$coarsePointer ? 'h-12' : ''}"
			disabled={busy || loading}
			onclick={() => join(true)}
		>
			{joinMutation.isPending && joinMutation.variables?.asMember
				? m.join_joining()
				: m.dashboard_joinAsMember()}
		</button>
	{/if}
	{#if !link}
		<button
			use:offlineGuard
			type="button"
			class="btn hover:preset-tonal text-primary-800-200 {$coarsePointer ? 'h-12' : ''}"
			disabled={busy}
			onclick={() => (declineOpen = true)}
		>
			{m.dashboard_decline()}
		</button>
	{/if}
	{#if ondismiss}
		<!-- A link is not refused: it stays valid for later. Last, after
		     Decline, so that the two are not mistaken for each other. -->
		<button
			type="button"
			class="btn hover:preset-tonal text-primary-800-200 {$coarsePointer ? 'h-12' : ''}"
			disabled={busy}
			onclick={() => ondismiss?.()}
		>
			{m.join_notNow()}
		</button>
	{/if}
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
			<BandAvatar logo={band.logo} name={band.name} size={56} />
			<div class="min-w-0 grow space-y-1">
				<svelte:element this={`h${headingLevel}`} id="{uid}-name" class="text-xl font-semibold wrap-anywhere">{band.name}</svelte:element>
				{#if band.tagline}
					<p class="text-sm text-surface-700-300">{band.tagline}</p>
				{/if}
				{#if isBoard}
					<span class="badge preset-tonal-warning gap-1.5">
						<Crown size={14} aria-hidden="true" />
						{m.dashboard_boardInvite()}
					</span>
				{/if}
				{#if (!isBoard && invitedBy) || validUntil}
					<p class="text-sm text-surface-600-400">
						{#if !isBoard && invitedBy}{m.dashboard_invitedBy({ name: invitedBy })}{' '}{/if}{validUntil}
					</p>
				{/if}
			</div>
		</div>

		{#if fanfare?.is_board}
			<BoardDuties
				{invitedBy}
				note={fanfare.board_seat_needed ? m.dashboard_boardSeatNeeded() : undefined}
			/>
		{/if}

		{#if instruments.length > 0}
			<fieldset class="space-y-2.5">
				<legend class="text-sm font-semibold">
					{m.dashboard_instrumentLegend()}
					<span class="font-normal text-surface-600-400">{m.dashboard_instrumentOptional()}</span>
				</legend>
				<div class="flex flex-wrap gap-2">
					{#each instruments as inst (inst.id)}
						{@const chosen = picked[band.slug] === inst.id}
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
		{:else if isBoard && !loading}
			<p class="text-sm text-surface-700-300">{m.dashboard_boardSetupHint()}</p>
		{/if}

		{#if error}
			<p class="col-span-full text-sm text-error-600-400" role="alert">{error}</p>
		{/if}

		<!-- Stacked in a narrow card with Join on top; one row in a wider one
		     with Join on the right, where MD3 puts the main action. The card's
		     width decides, not the window's: on the link page and in the detail
		     pane, the card stays narrow on a wide screen. Three buttons need
		     more room than two. In a compact card, the row sits beside the
		     name. -->
		<div class="flex flex-col gap-2 {actionRow} {compact ? '@min-[32rem]:col-start-2 @min-[32rem]:row-start-1 @min-[32rem]:self-center' : ''}">
			{@render actions()}
		</div>
	</div>
</section>

<ConfirmDialog
	bind:open={declineOpen}
	description={m.dashboard_declineConfirm({ band: band.name })}
	confirmLabel={m.dashboard_decline()}
	onConfirm={decline}
/>
