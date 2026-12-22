<script lang="ts">
import { Users } from '@lucide/svelte';
import { createMutation, createQuery } from '@tanstack/svelte-query';
import Avatar from '#lib/components/Avatar.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import MemberBadge from '#lib/components/MemberBadge.svelte';
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { formatDayMonth } from '#lib/format.ts';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { revealWhenLoaded } from '#lib/load-reveal.svelte.ts';
import { memberGroups, memberName } from '#lib/members.ts';
import { writeJson } from '#lib/mutations/write.ts';
import { blockedOffline, offlineGuard } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import type { MusicianItem } from '#lib/queries/musicians.ts';
import {
    expiredInvitationsOptions,
    musiciansOptions,
} from '#lib/queries/musicians.ts';
import { family } from '#lib/query.ts';
import { coarsePointer } from '#lib/stores/device.ts';
import { morphToDetail } from '#lib/view-transition.ts';

interface Props {
    slug: string;
    isBoard: boolean;
    currentId?: string;
}

const { slug, isBoard, currentId }: Props = $props();

// One shared query keyed by band: the musician detail reads the same key, so a
// mutation's optimistic setQueryData updates both master and detail at once.
const query = createQuery(() => musiciansOptions(slug));

let box = $state<HTMLDivElement>();
revealWhenLoaded(
    () => box,
    () => query.isPending,
);
// The same groups, in the same order, as the swipe between musicians. Only
// the board has pending invitations and members who left in them.
const { pending, onRoster, left } = $derived(
    memberGroups(query.data ?? [], isBoard),
);

const base = $derived(`/fanfare/${slug}/settings/members`);

// The invitations nobody answered in time, for the board to send again.
const expiredQuery = createQuery(() => ({
    ...expiredInvitationsOptions(slug),
    enabled: isBoard,
}));
const expired = $derived(isBoard ? (expiredQuery.data ?? []) : []);

/** When a pending invitation lapses, under its row. */
function pendingLine(mu: MusicianItem): string {
    return mu.invitation_expires_at
        ? m.musicians_awaitingUntil({
              date: formatDayMonth(mu.invitation_expires_at),
          })
        : m.musicians_awaitingResponse();
}

let reinviteError = $state('');

// Sent again to the identifier the board typed, for the same role. A guest
// is no longer offered: they come back as a member.
const reinviteMutation = createMutation(() => ({
    mutationFn: (mu: MusicianItem) =>
        writeJson('POST', `/api/fanfare/${slug}/musicians/invite`, {
            identifier: mu.user_name,
            role: mu.role === 'BOARD' ? 'BOARD' : 'MEMBER',
        }),
    meta: { invalidates: [family('musicians')] },
    onError: (err: Error) => {
        reinviteError = writeErrorMessage(err, m.musicians_failedToInvite);
    },
}));

/** Invite the person of a lapsed invitation again. */
function reinvite(mu: MusicianItem) {
    if (blockedOffline() || reinviteMutation.isPending) return;
    reinviteError = '';
    reinviteMutation.mutate(mu);
}
</script>

{#snippet row(mu: MusicianItem, secondary: string | null)}
	<a
		href="{base}/{mu.id}"
		aria-current={currentId === mu.id ? 'page' : undefined}
		use:morphToDetail
		class="block rounded-lg px-3 py-2.5 border-2 relative row-press transition-colors {currentId === mu.id ? 'bg-primary-500/10 border-primary-500/30' : 'border-transparent hover:bg-surface-100-900'}"
	>
		<div class="flex items-center gap-3 min-w-0">
			<!-- The instrument icon is shown as a badge on the photo. Its name
			     stays in the line under the musician's. -->
			<span class="relative flex shrink-0">
				<Avatar avatar={mu.avatar} name={memberName(mu)} />
				{#if mu.primary_instrument}
					<span class="absolute -right-1.5 -bottom-1.5 flex size-[18px] items-center justify-center rounded-full border border-surface-200-800 bg-surface-50-950" aria-hidden="true">
						<InstrumentIcon kind={mu.primary_instrument.kind} size={12} />
					</span>
				{/if}
			</span>
			<div class="min-w-0 flex-1">
				<div class="flex items-center gap-2 flex-wrap">
					<span class="font-medium text-sm line-clamp-1">{memberName(mu)}</span>
					<!-- Rows of members who left sit under their own heading. -->
					<MemberBadge board={mu.is_board} guest={mu.role === 'GUEST'} />
					<!-- Only the board is served the invitation: for anyone else,
					     nothing changed. -->
					{#if mu.board_invitation}
						<span class="badge preset-tonal-warning text-xs">{m.dashboard_boardInvite()}</span>
					{/if}
				</div>
				{#if secondary}
					<span class="block text-xs text-surface-400 line-clamp-1">{secondary}</span>
				{/if}
			</div>
		</div>
	</a>
{/snippet}

{#snippet groupHeading(text: string, tone: string)}
	<h2 class="text-xs font-semibold uppercase tracking-wider {tone} px-3 mb-1 mt-4 first:mt-0">{text}</h2>
{/snippet}

<div bind:this={box} class="space-y-1">
	{#if query.isPending}
		<!-- Rows with the markup of the members, so they are as tall: the
		     photo, the name and the instrument. -->
		<SkeletonRows count={9} class="space-y-1" rowClass="rounded-lg px-3 py-2.5 border-2 border-transparent">
			{#snippet row()}
				<div class="flex items-center gap-3 min-w-0">
					<span class="w-8 h-8 shrink-0 rounded-full bg-surface-200-800"></span>
					<div class="min-w-0 flex-1">
						<div class="text-sm font-medium"><TextBar length={12} /></div>
						<span class="block text-xs"><TextBar length={10} /></span>
					</div>
				</div>
			{/snippet}
		</SkeletonRows>
	{:else if query.isError}
		<LoadFailure retry={() => query.refetch()} compact />
	{:else}
		{#if pending.length > 0}
			{@render groupHeading(m.musicians_pendingInvitations({ count: pending.length }), 'text-warning-600-400')}
			{#each pending as mu (mu.id)}
				<!-- The name is the identifier it was invited with: a pending
				     invitation exposes nothing else of the account behind it. -->
				{@render row(mu, pendingLine(mu))}
			{/each}
		{/if}

		{#if onRoster.length === 0 && pending.length === 0 && left.length === 0}
			<EmptyState icon={Users} message={m.musicians_noActiveMembers()} />
		{:else}
			{#if pending.length > 0}
				{@render groupHeading(m.musicians_members({ count: onRoster.length }), 'text-surface-600-400')}
			{/if}
			{#each onRoster as mu (mu.id)}
				{@render row(mu, mu.primary_instrument ? instrumentKindLabel(mu.primary_instrument.kind) : null)}
			{/each}
		{/if}

		{#if expired.length > 0}
			{@render groupHeading(m.musicians_expiredInvitations({ count: expired.length }), 'text-surface-600-400')}
			{#if reinviteError}
				<p class="px-3 text-sm text-error-600-400" role="alert">{reinviteError}</p>
			{/if}
			<!-- Not a link: the invitation is over, its card would say nothing
			     more. The one thing to do is send it again. -->
			{#each expired as mu (mu.id)}
				<div class="flex items-center gap-3 rounded-lg border-2 border-transparent px-3 py-2.5">
					<Avatar avatar={null} name={memberName(mu)} />
					<div class="min-w-0 flex-1">
						<div class="flex items-center gap-2 flex-wrap">
							<span class="font-medium text-sm wrap-anywhere">{memberName(mu)}</span>
							<MemberBadge board={mu.is_board} />
						</div>
						{#if mu.invitation_expires_at}
							<span class="block text-xs text-surface-400">{m.musicians_expiredOn({ date: formatDayMonth(mu.invitation_expires_at) })}</span>
						{/if}
					</div>
					<button
						use:offlineGuard
						type="button"
						class="btn preset-tonal shrink-0 {$coarsePointer ? 'h-12' : ''}"
						disabled={reinviteMutation.isPending}
						onclick={() => reinvite(mu)}
					>
						{m.musicians_inviteAgain()}
					</button>
				</div>
			{/each}
		{/if}

		{#if left.length > 0}
			{@render groupHeading(m.musicians_leftMembers({ count: left.length }), 'text-surface-600-400')}
			{#each left as mu (mu.id)}
				{@render row(mu, null)}
			{/each}
		{/if}
	{/if}
</div>
