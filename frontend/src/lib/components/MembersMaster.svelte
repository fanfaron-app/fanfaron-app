<script lang="ts">
import { Users } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import Avatar from '#lib/components/Avatar.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import InstrumentIcon from '#lib/components/InstrumentIcon.svelte';
import LoadFailure from '#lib/components/LoadFailure.svelte';
import MemberBadge from '#lib/components/MemberBadge.svelte';
import SkeletonRows from '#lib/components/SkeletonRows.svelte';
import TextBar from '#lib/components/TextBar.svelte';
import { instrumentKindLabel } from '#lib/instruments.ts';
import { revealWhenLoaded } from '#lib/load-reveal.svelte.ts';
import { memberGroups } from '#lib/members.ts';
import * as m from '#lib/paraglide/messages.js';
import type { MusicianItem } from '#lib/queries/musicians.ts';
import { musiciansOptions } from '#lib/queries/musicians.ts';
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
				<Avatar avatar={mu.avatar} name={mu.user_name || m.musicians_newUser()} />
				{#if mu.primary_instrument}
					<span class="absolute -right-1.5 -bottom-1.5 flex size-[18px] items-center justify-center rounded-full border border-surface-200-800 bg-surface-50-950" aria-hidden="true">
						<InstrumentIcon kind={mu.primary_instrument.kind} size={12} />
					</span>
				{/if}
			</span>
			<div class="min-w-0 flex-1">
				<div class="flex items-center gap-2 flex-wrap">
					<span class="font-medium text-sm line-clamp-1">{mu.user_name || m.musicians_newUser()}</span>
					<!-- Rows of members who left sit under their own heading. -->
					<MemberBadge board={mu.is_board} guest={mu.role === 'GUEST'} />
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
				{@render row(mu, m.musicians_awaitingResponse())}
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

		{#if left.length > 0}
			{@render groupHeading(m.musicians_leftMembers({ count: left.length }), 'text-surface-600-400')}
			{#each left as mu (mu.id)}
				{@render row(mu, null)}
			{/each}
		{/if}
	{/if}
</div>
