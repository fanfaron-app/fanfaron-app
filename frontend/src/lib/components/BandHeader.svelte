<script lang="ts">
import { ArrowLeft, ChevronLeft, ChevronRight } from '@lucide/svelte';
import type { Snippet } from 'svelte';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import DemoTag from '#lib/components/DemoTag.svelte';
import HeaderActionButton from '#lib/components/HeaderActionButton.svelte';
import HeaderSearchButton from '#lib/components/HeaderSearchButton.svelte';
import HeaderSearchField from '#lib/components/HeaderSearchField.svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import * as m from '#lib/paraglide/messages.js';
import { userFanfares } from '#lib/stores/auth.ts';
import type { HeaderAction, HeaderSearch } from '#lib/stores/headerActions.ts';
import { headerAtRest } from '#lib/stores/headerRest.svelte.ts';
import { pageHeader } from '#lib/stores/pageHeader.ts';
import { wideContent } from '#lib/stores/wideContent.ts';
import { markLateralNavigation } from '#lib/view-transition.ts';

interface FanfareData {
    name: string;
    slug: string;
    tagline: string | null;
    logo: string | null;
}

interface Props {
    fanfare: FanfareData;
    headerHeight?: number;
    title?: string;
    /** Explicit subtitle, shown under a fixed title (wins over the store/brand). */
    subtitle?: string | null;
    actions?: HeaderAction[];
    showBranding?: boolean;
    /** Stays in place during page transitions, as the app bar does. Set on
     *  every branded header, and on the single-pane header of the aggregated
     *  scope. Only one header on screen may have it: a duplicate name cancels
     *  the whole transition. */
    anchored?: boolean;
    showBack?: boolean;
    backHref?: string | null;
    previousHref?: string | null;
    nextHref?: string | null;
    /** Show the band's name in the subtitle. A detail of the aggregated scope
     *  belongs to one band, and on a phone nothing else shows which. */
    showBandName?: boolean;
    /** A search the header opens in place of its title; otherwise the active
     *  page's, for an untitled header. */
    search?: HeaderSearch | null;
    /** Controls before the actions, such as a choice of view on a page wide
     *  enough to hold it. */
    controls?: Snippet;
}

let {
    fanfare,
    headerHeight = $bindable(0),
    title,
    subtitle = null,
    actions,
    showBranding = true,
    anchored = showBranding,
    showBack = true,
    backHref = null,
    previousHref = null,
    nextHref = null,
    showBandName = false,
    search = null,
    controls,
}: Props = $props();

// The explicit prop wins (the master-detail sidebar passes a fixed title);
// otherwise the active page's <PageHeader> drives title, actions and back link.
let effectiveTitle = $derived(title ?? $pageHeader.title);
// A fixed prop title marks this as a master-detail sidebar header, not the
// active page: it ignores the store's back link, title link AND actions (all of
// those belong to the detail pane's own header) and keeps showing band branding.
let effectiveActions = $derived(
    title != null ? (actions ?? []) : (actions ?? $pageHeader.actions),
);
// An explicit backHref lets a titled master (e.g. the members drill-in) show a
// back arrow; otherwise a titled sidebar ignores the store's back link.
let effectiveBackHref = $derived(
    backHref ?? (title != null ? null : $pageHeader.backHref),
);
// A step back within the page, from the store only, like its back link.
let effectiveOnBack = $derived(
    backHref != null || title != null ? null : $pageHeader.onBack,
);
// Only ever comes from the store: a titled master sidebar names a section, and
// a section has no second half to its name.
let effectiveTitleSuffix = $derived(
    title != null ? null : $pageHeader.titleSuffix,
);
let effectiveBadge = $derived(title != null ? null : $pageHeader.badge);
// An explicit subtitle prop wins (e.g. the setlist tune count in the reading
// master); otherwise a titled master sidebar ignores the store's subtitle.
let pageSubtitle = $derived(
    subtitle ?? (title != null ? null : $pageHeader.subtitle),
);
// A musician of several bands reads the band's name under the title of every
// page with a back arrow: the bottom bar only shows its logo, and two logos can
// look alike. A page titled with the band's name does not repeat it. The name
// comes last, so the page's own subtitle stays readable when the line is cut.
const multiBand = $derived(
    $userFanfares.filter((f) => !f.is_pending).length >= 2,
);
const nameBand = $derived(
    showBandName ||
        (showBranding &&
            title == null &&
            multiBand &&
            !!(effectiveBackHref || effectiveOnBack) &&
            effectiveTitle !== fanfare.name),
);
let effectiveSubtitle = $derived(
    nameBand
        ? [pageSubtitle, fanfare.name].filter(Boolean).join(' · ')
        : pageSubtitle,
);

let brandSubtitle = $derived(
    fanfare.tagline ? `${fanfare.name} · ${fanfare.tagline}` : fanfare.name,
);

// A titled header (a master sidebar) has its own search, or none; the active
// page's belongs to the untitled one.
let effectiveSearch = $derived(
    search ?? (title != null ? null : $pageHeader.search),
);

// MD3 drops the divider under a top app bar and lifts its container colour
// instead, but only while content actually passes beneath it. That is the
// mobile case: with two panes the header sits above its pane's scroller rather than
// over it, so there the divider stays and the tint never changes.
let scrollY = $state(0);
// A page that opens scrolled, as the agenda on today, counts as at its top
// while it stands where it opened (headerRest.svelte.ts).
const lifted = $derived(scrollY > 0 && !headerAtRest());
// The demo band's logo says so, as in the band switcher.
const isDemo = $derived(
    !!$userFanfares.find((f) => f.slug === fanfare.slug)?.is_demo,
);
</script>

{#snippet titleLine()}
	<!-- min-h-lh: a title still loading keeps its line, so the subtitle
	     below does not move when the title arrives. -->
	<h1 class="text-lg font-bold leading-tight truncate min-h-lh">{effectiveTitle}{#if effectiveTitleSuffix}{' '}<span class="ml-1.5 text-sm font-normal text-surface-500">{effectiveTitleSuffix}</span>{/if}</h1>
	{#if effectiveBadge}
		<span class="badge preset-tonal-surface text-xs shrink-0">{effectiveBadge}</span>
	{/if}
{/snippet}

{#snippet brandAvatar()}
	<span class="relative flex">
		<BandAvatar
			logo={fanfare.logo}
			name={fanfare.name}
			size={40}
			alt={m.common_bandLogo({ name: fanfare.name })}
			class="active:opacity-80 transition-opacity press-instant"
		/>
		{#if isDemo}
			<DemoTag class="separator-ring absolute -bottom-2.5 left-1/2 -translate-x-1/2" />
		{/if}
	</span>
{/snippet}

<svelte:window bind:scrollY />

<header
	bind:clientHeight={headerHeight}
	class="safe-bleed-x sticky top-0 z-30 transition-colors expanded:bg-surface-50-950 expanded:border-b expanded:border-surface-200-800 {lifted ? 'bg-surface-100-900' : 'bg-surface-50-950'}"
	class:vt-header={anchored}
	style="
		margin-top: calc(-1 * var(--sai-top));
		padding-top: calc(0.75rem + var(--sai-top));
		padding-bottom: 0.75rem;
	"
>
	<div class="flex items-center justify-between mx-auto px-4 min-h-12 {showBranding && $wideContent ? 'max-w-full' : showBranding ? 'max-w-3xl' : ''}">
		{#if effectiveSearch?.open}
			<HeaderSearchField search={effectiveSearch} />
		{:else}
		<div class="flex items-center gap-3 min-w-0">
			{#if (effectiveBackHref || effectiveOnBack) && showBack && (showBranding || !title)}
				<Tooltip label={m.common_back()}>
					{#snippet trigger(attrs)}
						{#if effectiveOnBack}
							<button
								{...attrs}
								type="button"
								onclick={effectiveOnBack}
								class="shrink-0 p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors press-instant"
								aria-label={m.common_back()}
							>
								<ArrowLeft size={24} />
							</button>
						{:else}
							<a
								{...attrs}
								href={effectiveBackHref}
								class="shrink-0 p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors press-instant"
								aria-label={m.common_back()}
							>
								<ArrowLeft size={24} />
							</a>
						{/if}
					{/snippet}
				</Tooltip>
			{:else if showBranding}
				<!-- Below 600 only: from 600 the logo heads the rail. The band
				     is switched from the bottom bar, so the logo only leads home. -->
				<a href="/fanfare/{fanfare.slug}/activity" class="relative touch-target medium:hidden shrink-0">
					{@render brandAvatar()}
				</a>
			{/if}
			<div class="min-w-0">
				<div class="flex items-center gap-2 min-w-0">{@render titleLine()}</div>
				{#if effectiveSubtitle}
					<p class="text-xs text-surface-500 truncate">{effectiveSubtitle}</p>
				{:else if showBranding && !effectiveBackHref && !effectiveOnBack}
					<p class="text-xs text-surface-500 truncate">{brandSubtitle}</p>
				{/if}
			</div>
		</div>

		<div class="flex items-center shrink-0">
			<!-- Prev/next pager (e.g. reading through the library or a setlist).
			     Shown from 600; below that the detail is navigated by swipe. Disabled slots keep the
			     pager width stable at the first/last item. -->
			{#if previousHref != null || nextHref != null}
				<div class="hidden medium:flex items-center">
					{#if previousHref}
						<Tooltip label={m.common_previous()}>
							{#snippet trigger(attrs)}
								<a
									{...attrs}
									href={previousHref}
									onclick={() => markLateralNavigation('prev')}
									aria-label={m.common_previous()}
									class="p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors press-instant"
								>
									<ChevronLeft size={24} />
								</a>
							{/snippet}
						</Tooltip>
					{:else}
						<span class="p-3 text-surface-400 opacity-40" aria-hidden="true">
							<ChevronLeft size={24} />
						</span>
					{/if}
					{#if nextHref}
						<Tooltip label={m.common_next()}>
							{#snippet trigger(attrs)}
								<a
									{...attrs}
									href={nextHref}
									onclick={() => markLateralNavigation('next')}
									aria-label={m.common_next()}
									class="p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors press-instant"
								>
									<ChevronRight size={24} />
								</a>
							{/snippet}
						</Tooltip>
					{:else}
						<span class="p-3 text-surface-400 opacity-40" aria-hidden="true">
							<ChevronRight size={24} />
						</span>
					{/if}
				</div>
			{/if}
			{@render controls?.()}
			{#if effectiveSearch}
				<HeaderSearchButton search={effectiveSearch} />
			{/if}
			{#each effectiveActions as action (action.label)}
				<HeaderActionButton {action} />
			{/each}
		</div>
		{/if}
	</div>
</header>
