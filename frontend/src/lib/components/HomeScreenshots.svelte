<script lang="ts">
import { ArrowUp, Check, Laptop, Smartphone } from '@lucide/svelte';
import { createQuery } from '@tanstack/svelte-query';
import { MediaQuery } from 'svelte/reactivity';
import { smoothAnchor } from '#lib/actions/smoothAnchor.ts';
import { formatPrice, pricesOptions, pricesSet } from '#lib/billing.ts';
import { NAV_BAR } from '#lib/breakpoints.ts';
import MediaViewer, {
    type ViewerItem,
} from '#lib/components/MediaViewer.svelte';
import SegmentedChoice from '#lib/components/SegmentedChoice.svelte';
import * as m from '#lib/paraglide/messages.js';
import { getLocale } from '#lib/paraglide/runtime.js';
import { isDarkTheme, THEME_CHANGE } from '#lib/theme.ts';

type Device = 'phone' | 'laptop';

// `just home-screenshots` writes these files from the store screenshots, one
// folder per language and theme. Each comes in two sizes, the thumbnail and a
// `-large` file for the viewer and dense screens, and in two formats, AVIF and
// WebP for browsers without AVIF. The service worker leaves them out of its
// precache: they only serve this page, which needs the network anyway.
const screens = [
    { file: '1-feed', title: m.home_feedTitle, text: m.home_feedText },
    { file: '2-event', title: m.home_eventTitle, text: m.home_eventText },
    { file: '3-reader', title: m.home_readerTitle, text: m.home_readerText },
    { file: '4-setlist', title: m.home_setlistTitle, text: m.home_setlistText },
    {
        file: '5-attendance',
        title: m.home_attendanceTitle,
        text: m.home_attendanceText,
    },
    {
        file: '6-expenses',
        title: m.home_expensesTitle,
        text: m.home_expensesText,
    },
];

// The phone screenshots by default. A narrow window always shows them, even if
// the visitor chose the computer ones before the window shrank: a computer
// screenshot would be too small to read there.
let device = $state<Device>('phone');
const narrow = new MediaQuery(NAV_BAR);
const shown = $derived<Device>(narrow.current ? 'phone' : device);

const options = [
    { value: 'phone' as const, label: m.home_phone(), icon: Smartphone },
    { value: 'laptop' as const, label: m.home_computer(), icon: Laptop },
];

// The screenshots follow the theme the page shows: the system's, or the one
// chosen in the settings.
let dark = $state(isDarkTheme());
$effect(() => {
    /** Follow the theme the page now shows. */
    const update = () => {
        dark = isDarkTheme();
    };
    const system = window.matchMedia('(prefers-color-scheme: dark)');
    system.addEventListener('change', update);
    window.addEventListener(THEME_CHANGE, update);
    return () => {
        system.removeEventListener('change', update);
        window.removeEventListener(THEME_CHANGE, update);
    };
});

type Format = 'avif' | 'webp';

/** The address of a screenshot, in the visitor's language and theme. */
const src = (file: string, kind: Device, size = '', format: Format = 'webp') =>
    `/screenshots/${getLocale()}/${kind}${dark ? '-dark' : ''}/${file}${size}.${format}`;

/** The sizes of a screenshot, for `srcset`. */
const srcset = (file: string, kind: Device, format: Format) => {
    const width = kind === 'phone' ? 540 : 1280;
    return `${src(file, kind, '', format)} ${width}w, ${src(file, kind, '-large', format)} ${width * 2}w`;
};

// A white pixel in AVIF. Browsers that can decode it get the AVIF files
// everywhere, the viewer included. The others get WebP.
const AVIF_PROBE =
    'data:image/avif;base64,AAAAHGZ0eXBhdmlmAAAAAG1pZjFhdmlmbWlhZgAAANZtZXRhAAAAAAAAACFoZGxyAAAAAAAAAABwaWN0AAAAAAAAAAAAAAAAAAAAACJpbG9jAAAAAERAAAEAAQAAAAAA+gABAAAAAAAAACEAAAAjaWluZgAAAAAAAQAAABVpbmZlAgAAAAABAABhdjAxAAAAAA5waXRtAAAAAAABAAAAVmlwcnAAAAA4aXBjbwAAAAxhdjFDgUBsAAAAABRpc3BlAAAAAAAAAAEAAAABAAAAEHBpeGkAAAAAAwwMDAAAABZpcG1hAAAAAAAAAAEAAQOBAgMAAAApbWRhdBIACghYAAa0BDQbhDITGUeHhiGJpppmgAAAkD+bDGCKZg==';

let format = $state<Format>('webp');
$effect(() => {
    const probe = new Image();
    probe.onload = () => {
        if (probe.width > 0) format = 'avif';
    };
    probe.src = AVIF_PROBE;
});

// What the app costs, next to the call to try it. The home page shows these
// screenshots on the website only, so the native apps never say it.
const pricesQuery = createQuery(() => pricesOptions());
const prices = $derived(pricesQuery.data);
// Under the free months: the prices after them, or what the months include
// while the prices are not both set. The points show with the prices only:
// without prices, there is nothing to cancel.
const priced = $derived(pricesSet(prices));
const afterFree = $derived(
    pricesSet(prices)
        ? m.home_pricingThen({
              monthly: formatPrice(prices.monthly_cents),
              yearly: formatPrice(prices.yearly_cents),
          })
        : m.pricing_freeMonthsBody(),
);
const points = [
    m.home_pointNoPayment,
    m.home_pointCancelOnline,
    m.home_pointAllFeatures,
];

// The viewer shows the large files of the screenshots on display.
let open = $state<number | null>(null);
const thumbs: HTMLButtonElement[] = $state([]);
const items = $derived<ViewerItem[]>(
    screens.map((screen) => ({
        kind: 'image' as const,
        src: src(screen.file, shown, '-large', format),
        alt: m.home_screenshotAlt({ screen: screen.title() }),
        title: screen.title(),
        text: screen.text(),
    })),
);
</script>

<!-- The call to try: up to the sign-in form. -->
{#snippet tryIt(extra = '')}
	<a href="#sign-in" use:smoothAnchor class="btn preset-filled-primary-500 {extra}">
		{m.home_tryIt()}
		<ArrowUp size={18} aria-hidden="true" />
	</a>
{/snippet}

<!-- A screenshot opens large in the viewer. -->
{#snippet thumbnail(screen: (typeof screens)[number], i: number, kind: Device)}
	{@const sizes = kind === 'phone' ? '(min-width: 600px) 280px, 240px' : '(min-width: 840px) 528px, calc(100vw - 4rem)'}
	<figure class="flex flex-col gap-3">
		<button type="button" bind:this={thumbs[i]} onclick={() => (open = i)} aria-label={m.home_enlargeScreenshot({ screen: screen.title() })} class="press-instant relative block w-full cursor-zoom-in overflow-hidden border border-surface-200-800 shadow-md {kind === 'phone' ? 'rounded-2xl' : 'rounded-xl'}">
			<picture class="block">
				<source type="image/avif" srcset={srcset(screen.file, kind, 'avif')} {sizes} />
				{#if kind === 'phone'}
					<img src={src(screen.file, kind)} srcset={srcset(screen.file, kind, 'webp')} {sizes} alt="" width="540" height="960" loading="lazy" class="block aspect-9/16 w-full bg-surface-50-950 object-cover" />
				{:else}
					<img src={src(screen.file, kind)} srcset={srcset(screen.file, kind, 'webp')} {sizes} alt="" width="1280" height="800" loading="lazy" class="block aspect-16/10 w-full bg-surface-50-950 object-cover" />
				{/if}
			</picture>
		</button>
		<figcaption class="flex flex-col gap-1">
			<span class="font-semibold">{screen.title()}</span>
			<span class="text-sm text-surface-700-300">{screen.text()}</span>
		</figcaption>
	</figure>
{/snippet}

<!-- Tighter above the screenshots on a wide screen, where their top shows at
     the bottom of the window under the sign-in panels. -->
<section id="screenshots" aria-labelledby="screenshots-heading" class="bg-surface-50-950 border-t border-surface-200-800 py-12 expanded:pt-10 expanded:pb-16">
	<div class="mx-auto flex max-w-6xl flex-col gap-8 expanded:gap-6">
		<h2 id="screenshots-heading" class="px-4 text-2xl font-bold medium:px-8 medium:text-center expanded:text-3xl">{m.home_screenshotsHeading()}</h2>
		<div class="hidden self-center medium:block">
			<SegmentedChoice {options} value={device} onchange={(v) => (device = v)} label={m.home_screenSize()} compact />
		</div>
		{#if shown === 'phone'}
			<!-- A row to swipe on a phone, the next screenshot cut at the edge to
			     show that there is more; a grid from medium up. -->
			<ul class="flex snap-x snap-mandatory scroll-px-4 gap-4 overflow-x-auto px-4 pb-2 medium:grid medium:grid-cols-2 medium:justify-items-center expanded:grid-cols-3 medium:gap-x-10 medium:gap-y-12 medium:overflow-visible medium:px-8">
				{#each screens as screen, i (screen.file)}
					<li class="w-60 shrink-0 snap-start medium:w-full medium:max-w-70">
						{@render thumbnail(screen, i, 'phone')}
					</li>
				{/each}
			</ul>
		{:else}
			<ul class="grid gap-x-10 gap-y-12 px-4 medium:px-8 expanded:grid-cols-2">
				{#each screens as screen, i (screen.file)}
					<li>
						{@render thumbnail(screen, i, 'laptop')}
					</li>
				{/each}
			</ul>
		{/if}
	</div>
</section>

<!-- The offer and the call to try it, together: the free months and the
     price, what reassures, and the one action. Until the prices arrive, the
     call alone. -->
<section id="pricing" aria-label={prices ? m.pricing_heading() : undefined} class="bg-surface-50-950 px-4 pb-12 medium:px-8 expanded:pb-16">
	{#if prices}
		<div class="card preset-tonal-primary mx-auto flex max-w-[68rem] flex-col gap-6 p-6 medium:p-8 expanded:flex-row expanded:items-center expanded:gap-10 expanded:p-11">
			<div class="flex flex-1 flex-col gap-2">
				<p class="text-2xl font-bold expanded:text-3xl">{m.pricing_freeMonths({ months: prices.free_months })}</p>
				<p class="expanded:text-lg">{afterFree}</p>
			</div>
			<div class="flex flex-1 flex-col gap-5">
				{#if priced}
					<ul class="flex flex-col gap-2.5">
						{#each points as point (point)}
							<li class="flex items-center gap-2.5">
								<Check size={20} aria-hidden="true" class="shrink-0" />
								{point()}
							</li>
						{/each}
					</ul>
				{/if}
				{@render tryIt('w-full medium:w-auto medium:self-start')}
			</div>
		</div>
	{:else}
		<div class="flex justify-center">{@render tryIt()}</div>
	{/if}
</section>

<MediaViewer {items} bind:index={open} thumbnail={(i) => thumbs[i] ?? null} />
