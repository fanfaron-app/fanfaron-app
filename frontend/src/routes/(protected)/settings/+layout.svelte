<script lang="ts">
import { Capacitor } from '@capacitor/core';
import type { LucideIcon } from '@lucide/svelte';
import {
    CalendarDays,
    ChevronRight,
    FlaskConical,
    Info,
    LogOut,
    Mail,
    Plus,
    ShieldCheck,
    SunMoon,
} from '@lucide/svelte';
import { apiUrl } from '#lib/api.ts';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import PendingSpinner from '#lib/components/PendingSpinner.svelte';
import ProfileHeader from '#lib/components/ProfileHeader.svelte';
import { initial } from '#lib/initial.ts';
import { LOCALE_NAMES } from '#lib/locales.ts';
import { FailedImages } from '#lib/offline/failed-images.ts';
import { offlineImage } from '#lib/offline/image.ts';
import * as m from '#lib/paraglide/messages.js';
import { getLocale } from '#lib/paraglide/runtime.js';
import { formatPhone } from '#lib/phone.ts';
import { auth, currentUser, userFanfares } from '#lib/stores/auth.ts';
import { isReadOnly } from '#lib/stores/readOnlyBand.ts';
import { getThemeMode, THEME_CHANGE, type ThemeMode } from '#lib/theme.ts';
import { page } from '$app/state';

const { children } = $props();
const failedImages = new FailedImages();

/** Whether the logout is on its way: the row waits, and a second tap does
 *  nothing. */
let leaving = $state(false);

/** Log out, once. */
async function logOut() {
    if (leaving) return;
    leaving = true;
    try {
        await auth.logout();
    } finally {
        leaving = false;
    }
}

// One settings menu for the whole account: the person's own settings, then one
// line per band, which opens that band's settings. It looks the same from any
// band, so a page is always found in the same place.
const base = '/settings';
const path = $derived(page.url.pathname);
// The bare route keeps the master full-width on mobile; any sub-route opens the
// detail pane. On desktop both stay visible (Personal is the default detail).
const showDetail = $derived(path !== base);

interface Section {
    href: string;
    label: string;
    icon: LucideIcon;
    /** What the page holds now, read without opening it. */
    status?: string;
    /** Pages opened from this one, which keep its line selected. */
    below?: string[];
}

// The theme belongs to the device: another tab may change it.
let themeMode = $state<ThemeMode>(getThemeMode());
$effect(() => {
    const sync = () => {
        themeMode = getThemeMode();
    };
    window.addEventListener(THEME_CHANGE, sync);
    return () => window.removeEventListener(THEME_CHANGE, sync);
});
const THEME_LABELS: Record<ThemeMode, () => string> = {
    auto: m.profile_themeAuto,
    light: m.profile_themeLight,
    dark: m.profile_themeDark,
};

// The ways to sign in, as the musician reads them.
const contactStatus = $derived(
    [
        $currentUser?.email,
        $currentUser?.phone ? formatPhone($currentUser.phone) : null,
    ]
        .filter(Boolean)
        .join(' · '),
);

const sections = $derived<Section[]>([
    {
        href: '/settings/contact',
        label: m.settings_contact(),
        icon: Mail,
        status: contactStatus,
        below: ['/settings/email', '/settings/phone'],
    },
    {
        href: '/settings/display',
        label: m.profile_display(),
        icon: SunMoon,
        status: `${LOCALE_NAMES[getLocale()]} · ${THEME_LABELS[themeMode]()}`,
    },
    {
        href: '/settings/calendar',
        label: m.profile_calendarFeeds(),
        icon: CalendarDays,
    },
    {
        href: '/settings/data',
        label: m.profile_yourData(),
        icon: ShieldCheck,
        status: m.settings_dataSubtitle(),
    },
]);

/** Whether `href`'s page, or one below it, is open. */
function isCurrent(href: string): boolean {
    return path === href || path.startsWith(`${href}/`);
}

// The email and phone pages open from the contact page: with two panes their
// header keeps a way back to it.
const nested = $derived(
    isCurrent('/settings/email') || isCurrent('/settings/phone'),
);

// Personal is the default detail on desktop, so its card is highlighted at the
// base route — but only on desktop. On mobile the base route is a neutral
// drill-in list where nothing is open yet.
const personalCurrent = $derived(isCurrent('/settings/personal'));
const personalDefault = $derived(path === base);

// The bands the musician plays in, in the order the band switcher shows them:
// always the same, whatever band was open. An invitation is not a band yet.
const bands = $derived($userFanfares.filter((f) => !f.is_pending));

/** What the band's line says of the musician's place in it. */
function roleLabel(role: 'MEMBER' | 'BOARD' | 'GUEST'): string {
    if (role === 'BOARD') return m.fanfare_board();
    if (role === 'GUEST') return m.musicians_roleGuest();
    return m.musicians_roleMember();
}

// The native apps say nothing of payment, so there an expired subscription
// is only a read-only band, for the board too.
const native = Capacitor.isNativePlatform();

const newBandActive = $derived(isCurrent('/settings/new-band'));
// The demo band's pane, open to every account: a look at a band in use,
// before founding one or whatever the right to found one.
const demoActive = $derived(isCurrent('/settings/demo'));
</script>

<div class="list-detail-shell vt-content">
	<!-- Master: the settings menu — full-width on mobile, sidebar on desktop -->
	<div class="{showDetail ? 'hidden expanded:flex' : 'flex'} flex-col expanded:border-r border-surface-200-800">
		<ProfileHeader title={m.settings_heading()} plain />
		<nav
			class="flex-1 relative expanded:overflow-y-auto px-3 pt-3 pb-[calc(4.5rem+var(--sai-bottom-max))] medium:pb-4 space-y-6"
			aria-label={m.settings_heading()}
		>
			<!-- The person, as the bands see them: opens the profile. -->
			<a
				href="/settings/personal"
				aria-current={personalCurrent ? 'page' : undefined}
				class="flex items-center gap-3 rounded-xl px-3 py-3 transition-colors {personalCurrent ? 'preset-tonal-primary' : personalDefault ? 'hover:bg-surface-100-900 active:bg-surface-200-800 expanded:preset-tonal-primary' : 'hover:bg-surface-100-900 active:bg-surface-200-800'}"
			>
				{#if $currentUser?.avatar && !failedImages.has($currentUser.avatar)}
					<img use:offlineImage={apiUrl($currentUser.avatar)} onerror={failedImages.onerror($currentUser.avatar)} alt="" class="w-12 h-12 rounded-full object-cover shrink-0" />
				{:else}
					<span class="w-12 h-12 rounded-full bg-primary-500 text-primary-contrast-500 flex items-center justify-center text-lg font-bold shrink-0">
						{initial($currentUser?.name ?? '?')}
					</span>
				{/if}
				<span class="flex-1 min-w-0">
					<span class="block truncate font-semibold">{$currentUser?.name}</span>
					<span class="block truncate text-sm text-surface-600-400">{m.settings_profileSubtitle()}</span>
				</span>
				<ChevronRight size={16} class="shrink-0 text-surface-400" />
			</a>

			<div class="space-y-1">
				<h2 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400 px-2 mb-1">{m.settings_you()}</h2>
				{#each sections as section (section.href)}
					{@const current = isCurrent(section.href) || (section.below ?? []).some(isCurrent)}
					{@const Icon = section.icon}
					<a
						href={section.href}
						aria-current={current ? 'page' : undefined}
						class="flex items-center gap-3 rounded-lg px-3 py-2.5 pointer-coarse:min-h-12 text-sm transition-colors {current ? 'preset-tonal-primary' : 'hover:bg-surface-100-900 active:bg-surface-200-800'}"
					>
						<Icon size={19} class="shrink-0 {current ? '' : 'text-surface-600-400'}" />
						<span class="flex-1 min-w-0">
							<span class="block {current ? 'font-semibold' : ''}">{section.label}</span>
							{#if section.status}
								<span class="block truncate text-xs {current ? '' : 'text-surface-600-400'}">{section.status}</span>
							{/if}
						</span>
						<ChevronRight size={16} class="shrink-0 text-surface-400" />
					</a>
				{/each}
			</div>

			<!-- The bands, then what makes another one: founding it, or trying the
			     demo band first. -->
			<div class="space-y-1">
				<h2 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400 px-2 mb-1">{m.settings_yourBands()}</h2>
				{#each bands as band (band.slug)}
					<!-- A band whose cover ran out: the board, who can renew it,
					     reads why; the others read what it means for them. -->
					{@const readOnly = isReadOnly(band)}
					<a
						href="/fanfare/{band.slug}/settings"
						class="flex items-center gap-3 rounded-lg px-3 py-2 text-sm transition-colors hover:bg-surface-100-900 active:bg-surface-200-800"
					>
						<BandAvatar logo={band.logo} name={band.name} size={40} />
						<span class="flex-1 min-w-0">
							<span class="block truncate">{band.name}</span>
							<span class="block truncate text-surface-600-400">{roleLabel(band.role)}</span>
						</span>
						{#if readOnly}
							<span class="badge preset-tonal-error shrink-0">{band.is_board && !native ? m.subscription_expired() : m.settings_readOnly()}</span>
						{/if}
						<ChevronRight size={16} class="shrink-0 text-surface-400" />
					</a>
				{/each}
				{#if $currentUser?.can_create_bands}
					<a
						href="/settings/new-band"
						aria-current={newBandActive ? 'page' : undefined}
						class="flex items-center gap-3 rounded-lg px-3 py-2.5 pointer-coarse:min-h-12 text-sm transition-colors {newBandActive ? 'preset-tonal-primary font-semibold' : 'hover:bg-surface-100-900 active:bg-surface-200-800'}"
					>
						<Plus size={19} class="shrink-0 {newBandActive ? '' : 'text-surface-600-400'}" />
						<span class="flex-1 min-w-0">{m.createBand_cta()}</span>
						<ChevronRight size={16} class="shrink-0 text-surface-400" />
					</a>
				{/if}
				<a
					href="/settings/demo"
					aria-current={demoActive ? 'page' : undefined}
					class="flex items-center gap-3 rounded-lg px-3 py-2.5 pointer-coarse:min-h-12 text-sm transition-colors {demoActive ? 'preset-tonal-primary font-semibold' : 'hover:bg-surface-100-900 active:bg-surface-200-800'}"
				>
					<FlaskConical size={19} class="shrink-0 {demoActive ? '' : 'text-surface-600-400'}" />
					<span class="flex-1 min-w-0">{m.demo_profileEntry()}</span>
					<ChevronRight size={16} class="shrink-0 text-surface-400" />
				</a>
			</div>

			<!-- More: About leaves to a public page and Sign out is an action, so
			     neither opens a detail pane. -->
			<div class="space-y-1">
				<h2 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400 px-2 mb-1">{m.nav_more()}</h2>
				<a
					href="/about"
					class="flex items-center gap-3 rounded-lg px-3 py-2.5 pointer-coarse:min-h-12 text-sm hover:bg-surface-100-900 active:bg-surface-200-800 transition-colors"
				>
					<Info size={19} class="shrink-0 text-surface-600-400" />
					<span class="flex-1 min-w-0">{m.about_heading()}</span>
				</a>
				<button
					type="button"
					onclick={logOut}
					aria-busy={leaving || undefined}
					class="w-full flex items-center gap-3 rounded-lg px-3 py-2.5 pointer-coarse:min-h-12 text-sm text-error-600-400 hover:bg-surface-100-900 active:bg-surface-200-800 transition-colors"
				>
					<span class="shrink-0"><PendingSpinner pending={leaving} size={19}><LogOut size={19} /></PendingSpinner></span>
					<span class="flex-1 min-w-0 text-left">{m.common_logout()}</span>
				</button>
			</div>
		</nav>
	</div>

	<!-- Detail: the selected pane, or Personal by default on desktop -->
	<div class="{showDetail ? 'expanded:flex' : 'hidden expanded:flex'} min-w-0 expanded:flex-col">
		<ProfileHeader detail {nested} />
		<div class="relative expanded:flex-1 expanded:overflow-y-auto expanded:px-6 expanded:pt-4 expanded:pb-6">
			<div class="p-4 pb-[calc(4.5rem+var(--sai-bottom-max))] medium:pb-6 expanded:p-0 expanded:pb-6 expanded:mx-auto expanded:max-w-3xl expanded:min-h-full">
				{@render children()}
			</div>
		</div>
	</div>
</div>
