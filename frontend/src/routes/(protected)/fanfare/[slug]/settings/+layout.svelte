<script lang="ts">
import { Capacitor } from '@capacitor/core';
import type { LucideIcon } from '@lucide/svelte';
import {
    Bell,
    CalendarDays,
    ChevronRight,
    CloudDownload,
    CreditCard,
    FileSpreadsheet,
    IdCard,
    LayoutGrid,
    Music,
    SlidersHorizontal,
    Tags,
    UserRound,
    Users,
} from '@lucide/svelte';
import BandHeader from '#lib/components/BandHeader.svelte';
import { featureAvailable } from '#lib/features.ts';
import { placeInBand } from '#lib/members.ts';
import { initLibrary, libraryOffline } from '#lib/offline/library.ts';
import * as m from '#lib/paraglide/messages.js';
import { userFanfares } from '#lib/stores/auth.ts';
import { configState } from '#lib/stores/config.svelte.ts';
import { isReadOnly } from '#lib/stores/readOnlyBand.ts';
import { page } from '$app/state';

const { data, children } = $props();

interface RailEntry {
    href: string;
    label: string;
    icon: LucideIcon;
    board?: boolean;
    /** Shown only while the band has this feature on. */
    feature?: string;
    /** Trailing state, shown in place of the chevron. */
    status?: string;
    /** Shown only when the entry applies. */
    shown?: boolean;
    /** Drawn as needing attention. */
    alert?: boolean;
}

const slug = $derived(page.params.slug);
const base = $derived(`/fanfare/${slug}/settings`);
// A sub-route (detail) is active whenever we are past the bare hub.
const showDetail = $derived(page.url.pathname !== base);
// The members section owns its own nested master-detail (drill-in): the settings
// layout steps aside so members can take the full width and replace the rail.
// Match /members and /members/... exactly — not /membership, which shares a prefix.
const isMasterDetailSection = $derived(
    page.url.pathname === `${base}/members` ||
        page.url.pathname.startsWith(`${base}/members/`),
);
// A pushed page (2nd level, e.g. members/invite or instruments/new) keeps its
// desktop back arrow; a root detail selected from the persistent rail does not.
const isNested = $derived(
    page.url.pathname.slice(base.length + 1).includes('/'),
);

// The reader's membership of the band, which carries its cover.
const membership = $derived($userFanfares.find((f) => f.slug === slug));
// The subscription shows once bands pay, on the website and in the Android
// app: the iOS app says nothing of payment. A demo band is never billed.
const billingShown = $derived(
    configState.billingLaunched &&
        Capacitor.getPlatform() !== 'ios' &&
        !membership?.is_demo,
);
const expired = $derived(isReadOnly(membership));
// The musician's place in the band, under the title.
const roleSentence = $derived(placeInBand(data.musician));

// Reads the stored preference only — the library size needs the server manifest,
// which a navigation rail has no business fetching.
$effect(() => {
    if (slug) initLibrary(slug);
});
const keptOffline = $derived(
    $libraryOffline.slug === slug && $libraryOffline.enabled,
);

// The band's settings, as one line of the settings menu opens them: what is
// the musician's own in this band, then the band itself, the board's lines
// shown to the board alone.
const groups = $derived([
    {
        title: m.settings_youInBand(),
        entries: [
            {
                href: `${base}/preferences`,
                label: m.settings_myPreferences(),
                icon: SlidersHorizontal,
            },
            {
                href: `${base}/notifications`,
                label: m.settings_notifications(),
                icon: Bell,
            },
            {
                href: `${base}/offline`,
                label: m.settings_offline(),
                icon: CloudDownload,
                status: keptOffline ? m.offline_keptAll() : undefined,
            },
            {
                href: `${base}/calendar`,
                label: m.calendar_heading(),
                icon: CalendarDays,
            },
            {
                href: `${base}/membership`,
                label: m.settings_membership(),
                icon: UserRound,
            },
        ] as RailEntry[],
    },
    {
        title: m.settings_theBand(),
        entries: [
            {
                href: `${base}/members`,
                label: m.fanfare_navMembers(),
                icon: Users,
            },
            {
                href: `${base}/identity`,
                label: m.settings_identity(),
                icon: IdCard,
                board: true,
            },
            {
                href: `${base}/instruments`,
                label: m.fanfare_navInstruments(),
                icon: Music,
                board: true,
            },
            {
                href: `${base}/sections`,
                label: m.settings_sections(),
                icon: LayoutGrid,
                board: true,
            },
            {
                href: `${base}/expense-categories`,
                label: m.settings_expenseCategories(),
                icon: Tags,
                feature: 'expenses',
            },
            {
                href: `${base}/exports`,
                label: m.settings_exports(),
                icon: FileSpreadsheet,
                board: true,
            },
            {
                href: `${base}/subscription`,
                label: m.settings_subscription(),
                icon: CreditCard,
                board: true,
                shown: billingShown,
                alert: expired,
                status: expired ? m.subscription_expired() : undefined,
            },
        ] as RailEntry[],
    },
]);
</script>

{#if isMasterDetailSection}
	{@render children()}
{:else}
<div class="list-detail-shell">
	<!-- Master: the settings list — full-width on mobile, persistent sidebar on desktop -->
	<div class="{showDetail ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
		<div class="hidden expanded:block">
			<!-- One line of the settings menu leads here, and the arrow leads back
			     to it, as from the musicians. The rail is pure navigation, so it
			     owns no header action: an explicit empty list stops the active
			     detail page's action (e.g. the members "invite" +) from leaking
			     into this sidebar header. -->
			<BandHeader
				fanfare={data.fanfare}
				title={data.fanfare.name}
				subtitle={roleSentence}
				actions={[]}
				backHref="/settings"
			/>
		</div>
		<nav class="flex-1 relative expanded:overflow-y-auto px-3 pt-3 pb-4 space-y-6" aria-label={m.settings_heading()}>
			{#each groups as group (group.title)}
				<div class="space-y-1">
					<h2 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400 px-2 mb-1">
						{group.title}
					</h2>
					{#each group.entries as entry (entry.href)}
						{#if (!entry.board || data.musician.is_board) && (!entry.feature || featureAvailable(data.fanfare, entry.feature)) && entry.shown !== false}
							{@const current = page.url.pathname === entry.href || page.url.pathname.startsWith(`${entry.href}/`)}
							{@const Icon = entry.icon}
							<a
								href={entry.href}
								aria-current={current ? 'page' : undefined}
								class="flex items-center gap-3 rounded-lg px-3 py-2.5 text-sm transition-colors {current ? 'preset-tonal-primary font-semibold' : entry.alert ? 'preset-tonal-error font-semibold' : 'hover:bg-surface-100-900 active:bg-surface-200-800'}"
							>
								<Icon size={19} class="shrink-0 {current ? '' : 'text-surface-600-400'}" />
								<span class="flex-1 min-w-0">{entry.label}</span>
								{#if entry.status}
									<span class="shrink-0 text-xs {entry.alert ? '' : 'text-surface-600-400'}">{entry.status}</span>
								{/if}
								<ChevronRight size={16} class="shrink-0 text-surface-400" />
							</a>
						{/if}
					{/each}
				</div>
			{/each}
		</nav>
	</div>

	<!-- Detail: the selected settings page, or the placeholder on the hub route -->
	<div data-detail-pane class="{showDetail ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
		{#if showDetail}
			<div class="hidden expanded:block">
				<BandHeader fanfare={data.fanfare} showBranding={false} showBack={isNested} />
			</div>
			<div class="relative expanded:flex-1 expanded:overflow-y-auto expanded:px-6 expanded:pt-4 expanded:pb-6">
				<div class="p-4 expanded:p-0 expanded:mx-auto expanded:max-w-3xl expanded:min-h-full">
					{@render children()}
				</div>
			</div>
		{:else}
			<!-- Hub placeholder: no header, rendered directly so EmptyState's
			     expanded:flex-1 fills and centers it, matching the other section placeholders. -->
			{@render children()}
		{/if}
	</div>
</div>
{/if}
