<script lang="ts">
import { createMutation } from '@tanstack/svelte-query';
import BandExportCard from '#lib/components/BandExportCard.svelte';
import BandHeader from '#lib/components/BandHeader.svelte';
import DemoBanner from '#lib/components/DemoBanner.svelte';
import EmailPrompt from '#lib/components/EmailPrompt.svelte';
import MemberPeek from '#lib/components/MemberPeek.svelte';
import ReadOnlyBanner from '#lib/components/ReadOnlyBanner.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { displayLocale } from '#lib/format.ts';
import { thenNext, writeJson } from '#lib/mutations/write.ts';
import { ALL_SCOPE } from '#lib/nav.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { qk } from '#lib/query.ts';
import { currentUser, userFanfares } from '#lib/stores/auth.ts';
import { bandBlocked } from '#lib/stores/bandBlocked.ts';
import { fab } from '#lib/stores/fab.svelte.ts';
import { isReadOnly, readOnlyBand } from '#lib/stores/readOnlyBand.ts';
import { wideContent } from '#lib/stores/wideContent.ts';
import { goto, refreshAll } from '$app/navigation';
import { page } from '$app/state';

const { data, children } = $props();

const isAll = $derived(page.params.slug === ALL_SCOPE);

// Bottom padding clears two floating things that stop floating at two different
// widths: the nav bar until 600, the FAB until 840. So three states, not two.
// The FAB's own height is only reserved while one is actually mounted — a member
// without create rights sees none and shouldn't get the extra margin.
// Without a band there is no nav bar, and the account footer takes its place.
// The attendance table fills the screen itself, down to the nav bar, and keeps
// the FAB's room on its own: padding here would only make the page scroll.
// The agenda keeps the FAB's room too, under its last row, where the floating
// Today button shares it.
const hasNav = $derived($userFanfares.some((f) => !f.is_pending));
const fillsScreen = $derived(
    page.route.id?.endsWith('/events/matrix') ?? false,
);
const isAgenda = $derived(page.route.id?.endsWith('/events') ?? false);
const bottomPad = $derived(
    !hasNav || fillsScreen
        ? ''
        : fab.count > 0 && !isAgenda
          ? 'pb-(--fab-room) expanded:pb-0'
          : 'pb-[calc(4.5rem+var(--sai-bottom-max))] medium:pb-0',
);

let error = $state('');
let headerHeight = $state(0);
let bannerHeight = $state(0);

// The reader's membership of the band, which carries its cover.
const membership = $derived(
    $userFanfares.find((f) => f.slug === page.params.slug),
);
const readOnly = $derived(!isAll && isReadOnly(membership));

// While the band is read-only, the write guard blocks what would change it.
// Reset on leave so it never sticks on another band or scope.
$effect(() => {
    readOnlyBand.set(readOnly ? (data.fanfare?.name ?? null) : null);
    return () => readOnlyBand.set(null);
});

// The panes below the banners are sized to the window less their height.
$effect(() => {
    const root = document.documentElement;
    root.style.setProperty('--banner-height', `${isAll ? 0 : bannerHeight}px`);
    return () => root.style.removeProperty('--banner-height');
});

// The API hands over the date the band actually goes away, grace period
// included: the job that deletes it owns when that is, not this page.
const deletionDate = $derived(
    data.fanfare?.deletion_scheduled_for
        ? new Date(data.fanfare.deletion_scheduled_for)
        : null,
);

// Single source of truth for the wide (master-detail) layout, derived from the
// route. Centralising this avoids the cleanup-ordering race that occurred when
// each section layout set/reset the store imperatively.
const wide = $derived.by(() => {
    const id = page.route.id ?? '';
    return (
        id.includes('/activity') ||
        id.includes('/events') ||
        id.includes('/announcements') ||
        id.includes('/expenses') ||
        id.includes('/partitions') ||
        id.includes('/settings')
    );
});

$effect(() => {
    wideContent.set(wide);
});

// While the scoped band is scheduled for deletion its pages are blocked; let the
// nav hide their links. Reset on leave so it never sticks on other scopes.
$effect(() => {
    bandBlocked.set(!!data.fanfare?.deletion_scheduled_for);
    return () => bandBlocked.set(false);
});

// Only while BandHeader is on screen: in the aggregated scope it is not
// rendered, and ScopeHeader sets the variable instead.
$effect(() => {
    if (headerHeight > 0) {
        document.documentElement.style.setProperty(
            '--header-height',
            `${headerHeight}px`,
        );
    }
});

// The band context carries the deletion date.
const cancelDeletionMutation = createMutation(() => ({
    ...thenNext([qk.fanfare(page.params.slug as string)], async () => {
        await refreshAll();
        await goto(`/fanfare/${page.params.slug}/events?reactivated=true`);
    }),
    mutationFn: () =>
        writeJson('POST', `/api/fanfare/${page.params.slug}/cancel-deletion`),
    onError: (err: Error) => {
        error = writeErrorMessage(err, m.fanfare_failedToCancelDeletion);
    },
}));

/** Take back the deletion of the band. */
function cancelDeletion() {
    if (blockedOffline()) return;
    error = '';
    cancelDeletionMutation.mutate();
}
</script>

<svelte:head>
	<title>{isAll ? 'Fanfaron.app' : `${data.fanfare?.name} - Fanfaron.app`}</title>
</svelte:head>

{#if isAll}
	<!-- Mirror the mono bottom-margin policy: one root-level container reserves
	     space for the fixed nav + FAB, so every aggregated section/detail clears
	     them without per-section padding. bottomPad carries the widths at which
	     each of the two stops floating. -->
	<div data-page-content class="container mx-auto max-w-full px-0 pt-0 {bottomPad}">
		{@render children()}
	</div>
{:else}
	<!-- `contents` keeps the sticky header from being trapped in a wrapper the
	     height of the header itself (which would let it scroll away); it then
	     sticks against the tall flex-1 column instead. `expanded:hidden` drops it
	     once the panes are side by side and each renders its own header — in
	     `medium` there is only one pane, so this header is still the right one. -->
	<div class={wide ? 'contents expanded:hidden' : 'contents'}>
		<BandHeader fanfare={data.fanfare} bind:headerHeight />
	</div>
	<!-- Measured, so the panes below are sized to what is left. -->
	<div bind:clientHeight={bannerHeight}>
		{#if membership?.is_demo}
			<DemoBanner />
		{/if}
		{#if readOnly}
			<ReadOnlyBanner band={data.fanfare.name} slug={data.fanfare.slug} isBoard={membership?.is_board ?? false} />
		{/if}
		<!-- The prompt is about a real band: the demo reaches nobody. -->
		{#if membership?.is_board && !membership.is_demo && !$currentUser?.email}
			<EmailPrompt band={data.fanfare.name} slug={data.fanfare.slug} cover={membership.cover} createdAt={membership.created_at} />
		{/if}
	</div>
	{#if data.fanfare.deletion_scheduled_for}
		<div data-page-content class="container mx-auto max-w-3xl p-4">
			<section class="space-y-4">
				{#if error}
					<div class="card preset-filled-error-500 p-3 text-sm" role="alert">{error}</div>
				{/if}

				<div class="card preset-filled-error-500 p-6 text-center space-y-4">
					<h2 class="text-xl font-bold">{m.fanfare_deletionScheduled()}</h2>
					<p>
						{@html m.fanfare_deletionMessage({
							date:
								deletionDate?.toLocaleDateString(displayLocale(), {
									year: 'numeric',
									month: 'long',
									day: 'numeric',
								}) ?? '',
						})}
					</p>
					<button
						type="button"
						class="btn preset-filled-surface-200-800"
						onclick={cancelDeletion}
						disabled={cancelDeletionMutation.isPending}
					>
						{cancelDeletionMutation.isPending ? m.fanfare_reactivating() : m.fanfare_reactivateBand()}
					</button>
				</div>

				<!-- The board can still take the band's data away before it is
				     deleted: the deletion notices link here. -->
				{#if membership?.is_board}
					<div class="card preset-outlined-surface-200-800 p-6">
						<BandExportCard slug={data.fanfare.slug} />
					</div>
				{/if}
			</section>
		</div>
	{:else}
		<div data-page-content class="container mx-auto {wide ? `max-w-full px-0 pt-0 ${bottomPad}` : 'max-w-3xl p-4 pb-[calc(4.5rem+var(--sai-bottom-max))] medium:pb-4'}">
			{@render children()}
		</div>
	{/if}
{/if}

<!-- One member card for the whole band, opened by MemberAvatar and MemberName. -->
<MemberPeek />
