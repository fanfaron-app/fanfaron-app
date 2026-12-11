<script lang="ts">
import { Newspaper } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import { MediaQuery } from 'svelte/reactivity';
import { TWO_PANES } from '#lib/breakpoints.ts';
import ActivityFeed from '#lib/components/ActivityFeed.svelte';
import BandHeader from '#lib/components/BandHeader.svelte';
import DetailPane from '#lib/components/DetailPane.svelte';
import EmptyState from '#lib/components/EmptyState.svelte';
import GettingStartedCard from '#lib/components/GettingStartedCard.svelte';
import HomeDashboard from '#lib/components/HomeDashboard.svelte';
import ImminentEvents from '#lib/components/ImminentEvents.svelte';
import MasterDetailHeader from '#lib/components/MasterDetailHeader.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import PendingInvitations from '#lib/components/PendingInvitations.svelte';
import ScopeHeader from '#lib/components/ScopeHeader.svelte';
import { featureAvailable } from '#lib/features.ts';
import type { ImminentEvent } from '#lib/imminent.ts';
import { ALL_SCOPE, inAggregate } from '#lib/nav.ts';
import { hasNoBand } from '#lib/onboarding.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    gettingStartedCandidates,
    gettingStartedOptions,
} from '#lib/queries/getting-started.ts';
import { imminentOptions } from '#lib/queries/imminent.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import { goto } from '$app/navigation';
import { page } from '$app/state';

const { data, children } = $props();

const isAll = $derived(page.params.slug === ALL_SCOPE);
// A polymorphic detail (event/piece/announcement/expense) occupies the pane.
const showDetail = $derived('targetId' in page.params);
// An invitation opened from the all-bands feed names no band in its address,
// so the pane's header takes the band that sent it.
const invitingBand = $derived(
    page.params.targetType === 'invitation'
        ? $userFanfares.find((f) => f.slug === page.params.targetId)
        : undefined,
);
const hasBands = $derived($userFanfares.filter(inAggregate).length > 0);
// Declining the last invitation, or leaving the last band, leaves nothing to
// show here. The load sends such an account to /start; this does it on the
// page already open.
$effect(() => {
    if (isAll && hasNoBand($userFanfares))
        goto('/start', { replaceState: true });
});

// The imminent events, shown at the top of the feed in either scope.
const scope = $derived(page.params.slug ?? ALL_SCOPE);
const imminent = createQuery(() => ({
    ...imminentOptions(scope),
    enabled: scope === ALL_SCOPE || featureAvailable(data.fanfare, 'events'),
    // The window moves with the clock: an event comes into it while the page
    // stays open.
    refetchInterval: 15 * 60_000,
}));
// A band's list does not say which band its events belong to: the page does.
const events = $derived.by((): ImminentEvent[] => {
    const items = imminent.data ?? [];
    // The aggregated list says which band each event belongs to.
    if (scope === ALL_SCOPE) return items as ImminentEvent[];
    return items.map((e) => ({
        ...e,
        fanfare_name: data.fanfare.name,
        fanfare_slug: scope,
        fanfare_logo: data.fanfare.logo,
    }));
});

// The first steps of a new band, for its board, in the band's own scope.
const gettingStarted = createQuery(() => ({
    ...gettingStartedOptions(scope),
    // Only a band the account knows to show one: no request for the others.
    enabled:
        !isAll && gettingStartedCandidates($userFanfares, scope).length > 0,
}));
// A board member who closed it finds it from the navigation instead.
const card = $derived(
    isAll || gettingStarted.data?.closed ? null : (gettingStarted.data ?? null),
);
// The card fills the empty detail pane when there is one, and tops the feed
// otherwise. One of the two, so that its heading is on the page once.
const twoPanes = new MediaQuery(TWO_PANES);
</script>

{#if isAll}
	{#if !hasBands}
		<!-- Invitations only: the feed is empty, so skip master-detail and show
		     them as a single centered column. With no invitation either, the
		     load sends the account to /start. -->
		<div class="container mx-auto max-w-3xl p-4">
			<HomeDashboard />
		</div>
	{:else}
		<div class="list-detail-shell">
			<!-- Master: chronological activity across all bands -->
			<div class="{showDetail ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
				<ScopeHeader title={m.activity_title()} />
				<div class="flex-1 relative expanded:overflow-y-auto px-4 pt-3 expanded:pb-4">
					<PendingInvitations />
					<ImminentEvents {events} />
					<ActivityFeed
						scope={ALL_SCOPE}
						currentActivityId={page.url.searchParams.get('a') ?? undefined}
					/>
				</div>
			</div>

			<!-- Detail pane: the selected item, or a placeholder on the base route -->
			<div data-detail-pane class="{showDetail ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
				{#if showDetail}
					<MasterDetailHeader isAll fanfare={data.fanfare ?? invitingBand} />
					<DetailPane>
						{@render children()}
					</DetailPane>
				{:else}
					{@render children()}
				{/if}
			</div>
		</div>
	{/if}
{:else}
	<div class="list-detail-shell">
		<!-- Master: this band's activity -->
		<div class="{showDetail ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
			<div class="hidden expanded:block">
				<BandHeader fanfare={data.fanfare} title={m.activity_title()} />
			</div>
			{#if !showDetail}
				<PageHeader title={m.activity_title()} />
			{/if}
			<div class="flex-1 relative expanded:overflow-y-auto px-4 pt-3">
				{#if card && !twoPanes.current}
					<div class="mb-4">
						<GettingStartedCard slug={data.fanfare.slug} {card} place="feed" />
					</div>
				{/if}
				<PendingInvitations />
				<ImminentEvents {events} showBand={false} />
				<ActivityFeed
					scope={data.fanfare.slug}
					showBand={false}
					currentActivityId={page.url.searchParams.get('a') ?? undefined}
				/>
			</div>
		</div>

		<!-- Detail pane: the selected item, or a placeholder on the base route -->
		<div data-detail-pane class="{showDetail ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
			{#if showDetail}
				<MasterDetailHeader isAll={false} fanfare={data.fanfare} />
				<DetailPane>
					{@render children()}
				</DetailPane>
			{:else if card && twoPanes.current}
				<div class="flex-1 overflow-y-auto p-6">
					<div class="mx-auto max-w-2xl">
						<GettingStartedCard slug={data.fanfare.slug} {card} place="pane" />
					</div>
				</div>
			{:else}
				<EmptyState icon={Newspaper} message={m.activity_selectHint()} />
			{/if}
		</div>
	</div>
{/if}
