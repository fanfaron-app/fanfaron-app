<script lang="ts">
import { Capacitor } from '@capacitor/core';
import {
    ArrowDown,
    CalendarDays,
    FileMusic,
    Gift,
    Globe,
    ListMusic,
    ReceiptEuro,
} from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import { smoothAnchor } from '#lib/actions/smoothAnchor.ts';
import { formatPrice, pricesOptions, pricesSet } from '#lib/billing.ts';
import { clientPlatform } from '#lib/client-version.ts';
import AppsComingSoon from '#lib/components/AppsComingSoon.svelte';
import HomeScreenshots from '#lib/components/HomeScreenshots.svelte';
import PublicFooter from '#lib/components/PublicFooter.svelte';
import { signInHref } from '#lib/invitation.ts';
import * as m from '#lib/paraglide/messages.js';
import { page } from '$app/state';

const { children } = $props();

// What the app does: beside the form on a wide screen, under it on a phone.
// The icons are the ones the app uses for these sections.
const features = [
    { icon: CalendarDays, label: m.auth_featureEvents },
    { icon: FileMusic, label: m.auth_featureSheetMusic },
    { icon: ListMusic, label: m.auth_featureSetlists },
    { icon: ReceiptEuro, label: m.auth_featureExpenses },
    // The icon of the all-bands view in the app.
    { icon: Globe, label: m.auth_featureMultiBand },
];

// The sign-in steps share this frame, so going from the address to the code
// only changes the card: on a wide screen the rest stays put. On a phone the
// code step keeps only the logo above the card, to leave room for the
// keyboard.
const isCodeStep = $derived(page.route.id === '/(signin)/verify');
// An invitation link signs in from its own one-column page: its code step
// stays one column too, rather than turning into the home page.
const fromInvitation = $derived(isCodeStep && signInHref() !== '/');
// Screenshots of the app under the first step, for a visitor who does not
// know it yet. Not in the Android app: whoever opens it already has it.
const showScreenshots = !Capacitor.isNativePlatform();
// The note about the store apps. Not in an installed app, from a store or
// from the browser.
const showApps = clientPlatform() === 'web';
// The price on the first screen, for a visitor who reads nothing below it.
// Only on the website: the native apps say nothing of payment.
const pricesQuery = createQuery(() => ({
    ...pricesOptions(),
    enabled: showScreenshots,
}));
const pricing = $derived.by(() => {
    const prices = pricesQuery.data;
    if (!prices) return null;
    if (!pricesSet(prices))
        return m.pricing_freeMonths({ months: prices.free_months });
    return m.home_pricingChip({
        months: prices.free_months,
        monthly: formatPrice(prices.monthly_cents),
    });
});
// The same on one line, for a phone.
const pricingShort = $derived.by(() => {
    const prices = pricesQuery.data;
    if (!prices) return null;
    if (!pricesSet(prices))
        return m.pricing_freeMonths({ months: prices.free_months });
    return m.home_pricingChipShort({
        months: prices.free_months,
        monthly: formatPrice(prices.monthly_cents),
    });
});
// The minimum height of the sign-in area. The first step fills the window,
// so the first screen holds only the header and the form: what follows is
// below it. On a wide screen, the code step fills it too, so the panels stay
// in place. On a phone, the code step keeps the height of
// `onboarding-screen`, for the keyboard.
const screenHeight = $derived.by(() => {
    if (!showScreenshots || fromInvitation) return '';
    if (isCodeStep) return 'expanded:min-h-svh';
    return 'min-h-svh';
});
</script>

{#snippet priceChip(text: string | null, wide = false)}
	<!-- A link down to the pricing card, which the first step only has. In
	     the panel of a wide screen, a button as wide as the one under it. -->
	{#if text && isCodeStep}
		<p class="{wide ? 'btn w-full' : 'rounded-2xl px-3 py-1.5'} flex items-center gap-2 preset-tonal-primary text-sm font-medium">
			<Gift size={18} aria-hidden="true" class="shrink-0" />
			{text}
		</p>
	{:else if text}
		<a href="#pricing" use:smoothAnchor class="{wide ? 'btn w-full' : 'rounded-2xl px-3 py-1.5 pointer-coarse:min-h-12'} press-instant flex items-center gap-2 preset-tonal-primary text-sm font-medium transition-colors hover:bg-primary-200-800 active:bg-primary-300-700">
			<Gift size={18} aria-hidden="true" class="shrink-0" />
			{text}
			<ArrowDown size={16} aria-hidden="true" class="shrink-0" />
		</a>
	{/if}
{/snippet}

{#snippet featureItem(feature: (typeof features)[number])}
	<li class="flex items-center gap-3.5 text-left">
		<span aria-hidden="true" class="size-10 shrink-0 rounded-lg bg-primary-100-900 text-primary-800-200 flex items-center justify-center">
			<feature.icon size={20} />
		</span>
		{feature.label()}
	</li>
{/snippet}

<!-- On a wide screen, the app's instruments behind the page; what the app
     does stands on frosted glass, the form on the card, both the same
     height. -->
<div class={fromInvitation ? '' : 'expanded:instrument-backdrop'}>
	<main class="onboarding-screen p-4 medium:p-8 {fromInvitation ? '' : 'expanded:max-w-6xl'} {screenHeight}">
		{#if !fromInvitation}
			<!-- Above the form on a phone, above both panels on a wide screen. -->
			<!-- On a phone's first step, the free room is shared above the header
			     and above the price, which goes to the bottom of the screen. -->
			<header class="{showScreenshots && !isCodeStep ? 'max-expanded:mt-auto' : ''} mb-6 flex flex-col items-center gap-3 text-center expanded:mb-9">
				<!-- The phone's code step keeps the logo alone, large. -->
				<div class="flex items-center gap-3 {isCodeStep ? 'flex-col expanded:flex-row' : ''}">
					<!-- Decorative alt: the app's name is written next to it. -->
					<img src="/icon.svg" alt="" width="72" height="72" class="{isCodeStep ? 'size-18 mb-2 expanded:mb-0' : 'size-10'} expanded:size-11" />
					<p class="font-bold {isCodeStep ? 'hidden text-3xl expanded:block' : 'text-xl'} expanded:text-2xl">{m.auth_appName()}</p>
				</div>
				<!-- What the app is for, the page's heading on the first step
				     only: the code step has its own. Like all below, off the
				     phone's code step, which needs the room for the keyboard. -->
				<svelte:element this={isCodeStep ? 'p' : 'h1'} class="{isCodeStep ? 'hidden expanded:block' : ''} text-3xl font-bold leading-tight tracking-tight break-words hyphens-auto expanded:text-5xl">{m.auth_headline()}</svelte:element>
				<p class="{isCodeStep ? 'hidden expanded:block' : ''} max-w-90 text-surface-600-400 expanded:max-w-none expanded:text-lg expanded:text-surface-700-300">{m.auth_tagline()}</p>
			</header>
		{/if}
		<div class="grid gap-6 {fromInvitation ? '' : 'expanded:grid-cols-2 expanded:items-stretch expanded:gap-12'}">
			{#if !fromInvitation}
				<!-- On a phone, the features come under the form instead. -->
				<div class="hidden flex-col justify-center gap-5 rounded-2xl border border-surface-200-800 bg-surface-50-950/60 p-8 shadow-xl backdrop-blur-md expanded:flex">
					<h2 class="text-xl font-semibold">{m.home_featuresHeading()}</h2>
					<ul class="flex flex-col gap-3.5">
						{#each features as feature (feature.icon)}
							{@render featureItem(feature)}
						{/each}
					</ul>
					{#if showScreenshots}
						<div class="flex min-h-10 items-center pointer-coarse:min-h-12">
							{@render priceChip(pricing, true)}
						</div>
					{/if}
					<!-- The screenshots are only under the first step. On the code
					     step, `invisible` keeps the button's room, so the panel does
					     not move, and takes it out of the tab order. -->
					{#if showScreenshots}
						<a href="#screenshots" use:smoothAnchor class="btn preset-tonal w-full {isCodeStep ? 'invisible' : ''}">
							{m.home_seeScreenshots()}
							<ArrowDown size={18} aria-hidden="true" />
						</a>
					{/if}
				</div>
			{/if}

			<!-- Tall enough for the longer step, its content centered: the card
			     keeps its size and place from one step to the next. -->
			<div id="sign-in" class={fromInvitation ? '' : 'expanded:flex expanded:flex-col expanded:justify-center expanded:min-h-[30rem] expanded:rounded-2xl expanded:border expanded:border-surface-200-800 expanded:p-8 expanded:bg-surface-50-950 expanded:shadow-xl'}>
				{@render children()}
			</div>
		</div>
		<!-- On a phone, the price at the bottom of the first screen, on one
		     line. Its arrow also says that more follows. Its room is kept from
		     the start, so nothing moves when the prices arrive or fail. -->
		{#if showScreenshots && !fromInvitation && !isCodeStep}
			<div class="mt-auto flex min-h-12 items-end justify-center pt-6 expanded:hidden">
				{@render priceChip(pricingShort)}
			</div>
		{/if}
		<!-- On a wide screen, the note about the store apps is under both
		     panels. It shows at both steps, so nothing moves between them. -->
		{#if showApps && !fromInvitation}
			<div class="mt-6 hidden expanded:block">
				<AppsComingSoon class="justify-center" />
			</div>
		{/if}
	</main>

	{#if showScreenshots && !isCodeStep}
		<!-- On a phone, what the app does, under the form. -->
		<section aria-labelledby="features-heading" class="flex flex-col gap-4 px-4 pt-8 pb-4 medium:px-8 expanded:hidden">
			<h2 id="features-heading" class="text-xl font-bold">{m.home_featuresHeading()}</h2>
			<ul class="flex flex-col gap-3.5">
				{#each features as feature (feature.icon)}
					{@render featureItem(feature)}
				{/each}
			</ul>
		</section>
		<HomeScreenshots />
		<!-- On a phone, the note about the store apps comes last. The first
		     screen is for the form and the price. -->
		{#if showApps}
			<div class="px-4 pb-8 medium:px-8 expanded:hidden">
				<AppsComingSoon />
			</div>
		{/if}
	{/if}

	<PublicFooter />
</div>
