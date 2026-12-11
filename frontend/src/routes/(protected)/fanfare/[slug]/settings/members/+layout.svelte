<script lang="ts">
import { Plus, Shirt } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import { untrack } from 'svelte';
import BandHeader from '#lib/components/BandHeader.svelte';
import Fab from '#lib/components/Fab.svelte';
import MemberSummaryDialog from '#lib/components/MemberSummaryDialog.svelte';
import MembersMaster from '#lib/components/MembersMaster.svelte';
import SwipeContainer from '#lib/components/SwipeContainer.svelte';
import { memberNeighbors } from '#lib/members.ts';
import * as m from '#lib/paraglide/messages.js';
import { musiciansOptions } from '#lib/queries/musicians.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { memberSummary } from '#lib/stores/memberSummary.svelte.ts';
import { page } from '$app/state';
import MusicianPage from './[musicianId]/+page.svelte';

const { data, children } = $props();

const slug = $derived(data.fanfare.slug);
const base = $derived(`/fanfare/${slug}/settings/members`);
// The bare list route keeps the master full-width on mobile; any sub-route
// (a musician, the invite form) opens the detail pane.
const showDetail = $derived(page.url.pathname !== base);
const isBoard = $derived(data.musician.is_board);

// Swipe between musicians, in the order of the list beside the card. The
// list and the card read the same query, so the neighbours need no request,
// and their previews show at once.
const cardId = $derived(page.params.musicianId ?? null);
const roster = createQuery(() => musiciansOptions(slug));
const neighbors = $derived(
    cardId
        ? memberNeighbors(roster.data ?? [], isBoard, cardId)
        : { previous: null, next: null },
);
const previousHref = $derived(
    neighbors.previous ? `${base}/${neighbors.previous.id}` : null,
);
const nextHref = $derived(
    neighbors.next ? `${base}/${neighbors.next.id}` : null,
);
// Handed to the previews so the committed one declares the header while it
// slides in, rather than the header waiting on the navigation behind it.
let committedSide = $state<'previous' | 'next' | null>(null);
// The musician the swipe committed to, read when it commits. The neighbours
// change as soon as the card does, before the side is reset: the new preview
// on that side must not take the header.
let committedId = $state<string | null>(null);
$effect.pre(() => {
    const side = committedSide;
    untrack(() => {
        committedId = side ? (neighbors[side]?.id ?? null) : null;
    });
});

// A dialog rather than a route: the counts are read in passing, next to the
// list they are counted from, and going back to that list is the only thing
// anybody does afterwards. `offlineSafe` because it reads the cache and sends
// nothing.
const masterActions: HeaderAction[] = $derived(
    isBoard
        ? [
              {
                  icon: Shirt,
                  label: m.musicians_summary(),
                  onclick: () => {
                      memberSummary.open = true;
                  },
                  primary: true,
                  offlineSafe: true,
              },
              {
                  icon: Plus,
                  label: m.musicians_inviteMusician(),
                  href: `${base}/invite`,
              },
          ]
        : [],
);
</script>

{#snippet previousPreview()}
	{#if neighbors.previous}
		<MusicianPage {data} preview musicianId={neighbors.previous.id} committed={committedId === neighbors.previous.id} />
	{/if}
{/snippet}

{#snippet nextPreview()}
	{#if neighbors.next}
		<MusicianPage {data} preview musicianId={neighbors.next.id} committed={committedId === neighbors.next.id} />
	{/if}
{/snippet}

<div class="list-detail-shell">
	<!-- Master: the musicians list, replacing the settings rail (drill-in). -->
	<div class="{showDetail ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
		<div class="hidden expanded:block">
			<BandHeader
				fanfare={data.fanfare}
				title={m.fanfare_navMembers()}
				actions={masterActions}
				backHref={`/fanfare/${slug}/settings`}
			/>
		</div>
		<div class="flex-1 relative expanded:overflow-y-auto px-3 pt-3 pb-4">
			<MembersMaster {slug} {isBoard} currentId={page.params.musicianId} />
		</div>
	</div>

	<!-- Detail: the selected musician, the invite form, or a placeholder. -->
	<div data-detail-pane class="{showDetail ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
		{#if showDetail}
			<div class="hidden expanded:block">
				<BandHeader fanfare={data.fanfare} showBranding={false} showBack={false} />
			</div>
			<div class="relative expanded:flex-1 expanded:overflow-y-auto expanded:px-6 expanded:pt-4 expanded:pb-6">
				<div class="p-4 expanded:p-0 expanded:mx-auto expanded:max-w-3xl expanded:min-h-full">
					{#if cardId}
						<SwipeContainer
							fillToBottom
							{previousHref}
							{nextHref}
							previous={neighbors.previous ? previousPreview : undefined}
							next={neighbors.next ? nextPreview : undefined}
							bind:committedSide
						>
							{@render children()}
						</SwipeContainer>
					{:else}
						{@render children()}
					{/if}
				</div>
			</div>
		{:else}
			{@render children()}
		{/if}
	</div>
</div>

{#if !showDetail && isBoard}
	<Fab href="{base}/invite" label={m.musicians_inviteMusician()} />
{/if}

{#if isBoard}
	<MemberSummaryDialog bind:open={memberSummary.open} {slug} />
{/if}
