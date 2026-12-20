<script lang="ts">
import {
    CalendarDays,
    Check,
    ChevronRight,
    Ellipsis,
    FileMusic,
    Globe,
    ListChecks,
    Megaphone,
    Newspaper,
    ReceiptEuro,
} from '@lucide/svelte';
import {
    Dialog,
    Menu,
    Navigation,
    Portal,
} from '@skeletonlabs/skeleton-svelte';
import { createQueries, useQueryClient } from '@tanstack/svelte-query';
import { untrack } from 'svelte';
import type { HTMLAnchorAttributes } from 'svelte/elements';
import { prefersReducedMotion } from 'svelte/motion';
import { MediaQuery } from 'svelte/reactivity';
import { fade } from 'svelte/transition';
import { navBarHeight } from '#lib/actions/navBarHeight.ts';
import { AGENDA_TODAY } from '#lib/agenda.svelte.ts';
import { apiUrl } from '#lib/api.ts';
import { NAV_BAR } from '#lib/breakpoints.ts';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import BandStack from '#lib/components/BandStack.svelte';
import DemoTag from '#lib/components/DemoTag.svelte';
import ScopeSwitcher from '#lib/components/ScopeSwitcher.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import { currentEnvironment, environmentLabel } from '#lib/environment.ts';
import { type FeatureFlags, featureAvailable } from '#lib/features.ts';
import { tapHaptic } from '#lib/haptics.ts';
import { initial } from '#lib/initial.ts';
import { ALL_SCOPE, onRoster, scopeEntries, sectionHref } from '#lib/nav.ts';
import { FailedImages } from '#lib/offline/failed-images.ts';
import { offlineImage } from '#lib/offline/image.ts';
import * as m from '#lib/paraglide/messages.js';
import {
    gettingStartedCandidates,
    gettingStartedOptions,
} from '#lib/queries/getting-started.ts';
import { currentUser } from '#lib/stores/auth.ts';
import { badges } from '#lib/stores/badges.ts';
import { bandBlocked } from '#lib/stores/bandBlocked.ts';
import { scopeSwitcher } from '#lib/stores/scopeSwitcher.svelte.ts';
import { navigating, page } from '$app/state';

interface FanfareInfo extends FeatureFlags {
    name: string;
    slug: string;
    logo: string | null;
    is_demo?: boolean;
    is_board?: boolean;
    is_pending?: boolean;
    getting_started_until?: string | null;
}

interface Props {
    fanfares: FanfareInfo[];
    scope: string;
}

const { fanfares, scope }: Props = $props();
const failedImages = new FailedImages();

/** Duration of a decorative animation, zeroed when the user asked for less motion. */
function motionMs(ms: number): number {
    return prefersReducedMotion.current ? 0 : ms;
}

const barVisible = new MediaQuery(NAV_BAR);

let drawerOpen = $state(false);
// The drawer and the band switcher belong to the bottom bar. A window that
// grows past it (a tablet turned) closes them, rather than leave them as
// dialogs beside the rail, which lists the bands itself. The band menu belongs
// to the rail, so a window that shrinks to the bar closes it the same way:
// left open, it would float with no logo to hang from.
let bandMenuOpen = $state(false);
$effect(() => {
    if (barVisible.current) {
        bandMenuOpen = false;
        return;
    }
    drawerOpen = false;
    scopeSwitcher.open = false;
});
const isAll = $derived(scope === ALL_SCOPE);
// Outside production, which server this is, on the rail's icon.
const envLabel = environmentLabel(currentEnvironment());
// The bands come without the pending ones: a second band to switch to brings
// the bands to the foot of the rail, and below 600 the band entry of the bar.
const hasMultipleFanfares = $derived(fanfares.length > 1);
// The bands "All my bands" stands for. A user who is a guest everywhere has none,
// and the aggregated entry is dropped rather than shown leading to an empty feed.
const rosterFanfares = $derived(fanfares.filter(onRoster));
// While the scoped band is in its deletion grace period its section pages are
// blocked, so hide their links; the band switcher and settings stay.
const sectionsBlocked = $derived(!isAll && $bandBlocked);

const scopedBand = $derived(fanfares.find((f) => f.slug === scope));
// The entries of the band menu and of the foot of the rail.
const bandEntries = $derived(scopeEntries(fanfares, scope, page.url.pathname));

// Whether a section shows for the active scope: the scoped band's toggle in
// mono, or any band that still has it enabled in the aggregated "all" scope.
function sectionOn(section: string): boolean {
    if (isAll) return rosterFanfares.some((f) => featureAvailable(f, section));
    return scopedBand ? featureAvailable(scopedBand, section) : true;
}

// Badge counts for the active scope: a single band's counts in mono, the sum
// across the bands "All my bands" covers in the aggregated scope — the endpoint
// returns guest bands too, so they can be badged while browsing them.
const counts = $derived.by(() => {
    if (!isAll) return $badges[scope];
    let unansweredEvents = 0;
    let unreadAnnouncements = 0;
    let pendingExpenses = 0;
    for (const f of rosterFanfares) {
        const c = $badges[f.slug];
        if (!c) continue;
        unansweredEvents += c.unansweredEvents;
        unreadAnnouncements += c.unreadAnnouncements;
        pendingExpenses += c.pendingExpenses;
    }
    return { unansweredEvents, unreadAnnouncements, pendingExpenses };
});

// Label of the active scope: the current band in mono, "All bands" otherwise.
const scopeName = $derived(
    isAll
        ? m.nav_allBands()
        : (fanfares.find((f) => f.slug === scope)?.name ?? ''),
);

const homeItem = $derived({
    href: sectionHref(scope, 'activity'),
    label: m.activity_title(),
    icon: Newspaper,
    badge: 0,
});

const announcementsItem = $derived({
    href: sectionHref(scope, 'announcements'),
    label: m.fanfare_navAnnouncements(),
    icon: Megaphone,
    badge: counts?.unreadAnnouncements ?? 0,
});

const eventsItem = $derived({
    href: sectionHref(scope, 'events'),
    label: m.fanfare_navEvents(),
    icon: CalendarDays,
    badge: counts?.unansweredEvents ?? 0,
});

const partitionsItem = $derived({
    href: sectionHref(scope, 'partitions'),
    label: m.fanfare_navPartitions(),
    icon: FileMusic,
    badge: 0,
});

const expensesItem = $derived({
    href: sectionHref(scope, 'expenses'),
    label: m.fanfare_navExpenses(),
    icon: ReceiptEuro,
    badge: counts?.pendingExpenses ?? 0,
});

// Mobile bottom bar: Home plus Events and Sheet music (when enabled);
// Announcements, Expenses, and the settings with the account actions
// live in the "More" drawer.
const mobileItems = $derived.by(() => {
    if (sectionsBlocked) return [];
    const items = [homeItem];
    if (sectionOn('events')) items.push(eventsItem);
    if (sectionOn('partitions')) items.push(partitionsItem);
    return items;
});

// Desktop rail header: Home plus every enabled section.
const railItems = $derived.by(() => {
    if (sectionsBlocked) return [];
    const items = [homeItem];
    if (sectionOn('announcements')) items.push(announcementsItem);
    if (sectionOn('events')) items.push(eventsItem);
    if (sectionOn('partitions')) items.push(partitionsItem);
    if (sectionOn('expenses')) items.push(expensesItem);
    return items;
});

// The band entry of the bottom bar. It waits for the scoped band to be known:
// a slug that is not one of the user's bands is about to be redirected.
const bandEntryShown = $derived(hasMultipleFanfares && (isAll || !!scopedBand));

// Column count follows the visible tabs, the band entry and the "More" button
// so the bar stays evenly spaced when a section is hidden. Static classes keep
// Tailwind happy.
const mobileColsClass = $derived(
    ['grid-cols-2', 'grid-cols-3', 'grid-cols-4', 'grid-cols-5'][
        mobileItems.length + (bandEntryShown ? 1 : 0) - 1
    ] ?? 'grid-cols-4',
);

// A tab must light up on tap, not once the destination has loaded: page.url
// only changes when the navigation resolves, so the pending target wins.
const activePath = $derived(navigating.to?.url.pathname ?? page.url.pathname);

function isActive(href: string): boolean {
    return activePath.startsWith(href);
}

// The settings menu, and the settings of a band, which one of its lines opens.
const settingsActive = $derived(
    /^\/settings(\/|$)/.test(activePath) ||
        /^\/fanfare\/[^/]+\/settings(\/|$)/.test(activePath),
);

// The "More" tab shows the sum of the badges in its drawer: without it, the
// claims to process and the unread announcements only show once it is open.
const moreBadge = $derived(
    sectionsBlocked
        ? 0
        : (sectionOn('announcements') ? announcementsItem.badge : 0) +
              (sectionOn('expenses') ? expensesItem.badge : 0),
);

// The "More" tab reflects the pages reachable from its drawer.
const moreActive = $derived(
    /\/getting-started$/.test(activePath) ||
        isActive(announcementsItem.href) ||
        isActive(expensesItem.href) ||
        /\/settings(\/|$)/.test(activePath),
);

// Tapping the tab you already sit on scrolls back to the top, or to today in
// the agenda; tapping it from a deeper page of that section still lets the
// link pop back to its root.
function onTabTap(event: MouseEvent, href: string) {
    if (page.url.pathname === href && href.endsWith('/events')) {
        event.preventDefault();
        window.dispatchEvent(new Event(AGENDA_TODAY));
        return;
    }
    if (page.url.pathname === href) {
        event.preventDefault();
        window.scrollTo({
            top: 0,
            behavior: prefersReducedMotion.current ? 'auto' : 'smooth',
        });
        return;
    }
    tapHaptic();
}

function openDrawer() {
    tapHaptic();
    drawerOpen = true;
}

/** Open the list of the bands, from the band entry of the bottom bar. */
function openSwitcher() {
    tapHaptic();
    scopeSwitcher.open = true;
}

// The bands at the foot of the rail show only while they fit without
// scrolling the rail.
let railEl: HTMLElement | undefined = $state();
let bandsFit = $state(true);

/** Show the bands at the foot of the rail when it has the room for them. */
function fitBands() {
    const root = railEl?.querySelector<HTMLElement>('[data-part="root"]');
    const header = root?.querySelector<HTMLElement>('[data-part="header"]');
    const footer = root?.querySelector<HTMLElement>('[data-part="footer"]');
    const bands = root?.querySelector<HTMLElement>('[data-rail-bands]');
    if (!root || !header || !footer || !bands) return;
    if (bandsFit) {
        bandsFit = root.scrollHeight <= root.clientHeight + 1;
        return;
    }
    // The room left between the tabs and the foot of the rail.
    const gap = Number.parseFloat(getComputedStyle(root).rowGap) || 0;
    const free =
        footer.offsetTop - header.offsetTop - header.offsetHeight - gap;
    bandsFit = free >= bands.offsetHeight;
}

// Checked again when the window, the tabs, the foot or the bands change size.
$effect(() => {
    // The bands block comes and goes with a second band.
    hasMultipleFanfares;
    if (!railEl) return;
    const observer = new ResizeObserver(fitBands);
    observer.observe(railEl);
    for (const part of railEl.querySelectorAll(
        '[data-part="header"], [data-part="footer"], [data-rail-bands]',
    ))
        observer.observe(part);
    return () => observer.disconnect();
});

const userLabel = $derived($currentUser?.name || $currentUser?.email || '');

// The getting started page of a new band, while its card has steps left: the
// scoped band, or in the aggregated scope the first new band that has one.
// Closing the card in the feed leaves this entry: it goes with the last step,
// or with the card's lifetime.
const startCandidates = $derived(gettingStartedCandidates(fanfares, scope));
// No `combine`: svelte-query reads the keys of what it returns, and the
// answer here is often null.
const startQueries = createQueries(() => ({
    queries: startCandidates.map((f) => gettingStartedOptions(f.slug)),
}));
// A step is done on another page than the card's: the count follows from one
// page to the next.
const queryClient = useQueryClient();
$effect(() => {
    page.url.pathname;
    for (const f of untrack(() => startCandidates))
        queryClient.invalidateQueries({
            queryKey: gettingStartedOptions(f.slug).queryKey,
        });
});
const startItem = $derived.by(() => {
    if (sectionsBlocked) return null;
    const i = startQueries.findIndex((q) => q.data);
    const card = startQueries[i]?.data;
    if (!card) return null;
    const band = startCandidates[i];
    const done = card.steps.filter((s) => s.done).length;
    const total = card.steps.length;
    return {
        href: `/fanfare/${band.slug}/getting-started`,
        band: band.name,
        count: `${done}/${total}`,
        progress: m.gettingStarted_progress({ done, total }),
    };
});
</script>

<!-- A rail pill shows at once and only fades out. It takes over from the
     press layer, which goes away as soon as the pill mounts. With a fade-in,
     the entry had no pill for a moment, and the view transition kept that
     frame on screen. The transition must be global: the enclosing block mounts
     and unmounts the pill, so a local transition would never play. -->
{#snippet navPill()}
    <span class="nav-pill rail-pill" out:fade|global={{ duration: motionMs(150) }}></span>
{/snippet}

<!-- Each bar tab keeps its own pill, as in MD3: the pill of the new tab grows
     in place from its centre while the old one shrinks back. It never travels
     between tabs. Its class gives it a view transition name of its own. -->
{#snippet barPill(active: boolean, tab: string)}
    <span class="nav-pill bar-pill pill-{tab}" class:on={active}></span>
{/snippet}

{#snippet navTrigger(item: (typeof mobileItems)[number], extraClass: string, bar: boolean)}
    <Navigation.TriggerAnchor
        href={item.href}
        onclick={(event: MouseEvent) => onTabTap(event, item.href)}
        class="{extraClass} {isActive(item.href) ? '!text-primary-800-200' : ''}"
        aria-current={isActive(item.href) ? 'page' : undefined}
    >
        <span class="nav-indicator relative">
            {#if bar}
                {@render barPill(isActive(item.href), item.href.split('/').pop() ?? '')}
            {:else if isActive(item.href)}
                {@render navPill()}
            {/if}
            <item.icon size={22} />
            {@render iconBadge(item.badge)}
        </span>
        <Navigation.TriggerText>{item.label}</Navigation.TriggerText>
    </Navigation.TriggerAnchor>
{/snippet}

{#snippet iconBadge(count: number)}
    {#if count > 0}
        <span
            class="absolute -top-1.5 -right-2.5 min-w-[18px] h-[18px] px-1 flex items-center justify-center rounded-full bg-error-500 text-white text-[10px] font-bold leading-none"
        >
            {count > 99 ? '99+' : count}
        </span>
    {/if}
{/snippet}

{#snippet userAvatar(size: number)}
    {#if $currentUser?.avatar && !failedImages.has($currentUser.avatar)}
        <img use:offlineImage={apiUrl($currentUser.avatar)} onerror={failedImages.onerror($currentUser.avatar)} alt="" class="rounded-full object-cover" style:width="{size}px" style:height="{size}px" />
    {:else}
        <span class="rounded-full bg-surface-300-700 flex items-center justify-center text-[10px] font-bold" style:width="{size}px" style:height="{size}px">
            {initial(userLabel || '?')}
        </span>
    {/if}
{/snippet}

{#snippet scopeLogo()}
    <span class="relative flex">
        {#if isAll && rosterFanfares.length > 0}
            <BandStack bands={rosterFanfares} />
        {:else if scopedBand}
            <BandAvatar logo={scopedBand.logo} name={scopedBand.name} size={40} alt={m.common_bandLogo({ name: scopedBand.name })} />
        {:else}
            <img src="/icon.svg" alt="fanfaron.app" width="40" height="40" class="size-10" />
        {/if}
        <!-- The demo band's tag takes the foot of the logo; the server's
             name then goes to its top. -->
        {#if scopedBand?.is_demo && !isAll}
            <DemoTag class="separator-ring absolute -bottom-2.5 left-1/2 -translate-x-1/2" />
        {/if}
        {#if envLabel}
            <span class="badge preset-filled-primary-500 separator-ring absolute {scopedBand?.is_demo && !isAll ? '-top-2.5' : '-bottom-2.5'} left-1/2 -translate-x-1/2 px-1.5 py-0 text-[10px] leading-4">{envLabel}</span>
        {/if}
    </span>
{/snippet}

<!-- The same bands as the foot of the rail, which may lack the room to show
     them. Each entry is a link, so it opens in a new tab too: the menu types
     the item's attributes for a div, hence the cast. -->
{#snippet bandMenuItems()}
    {#each bandEntries as entry (entry.scope)}
        <Menu.Item value={entry.scope} class="min-h-12 !justify-start gap-3">
            {#snippet element(attributes)}
                {@const link = attributes as HTMLAnchorAttributes}
                <a {...link} href={entry.href} aria-current={entry.current ? 'page' : undefined}>
                    {#if entry.band}
                        <BandAvatar logo={entry.band.logo} name={entry.band.name} size={28} />
                    {:else}
                        <span class="size-7 rounded-full bg-surface-300-700 flex items-center justify-center shrink-0">
                            <Globe size={16} />
                        </span>
                    {/if}
                    <span class="truncate {entry.current ? 'font-semibold text-primary-800-200' : ''}">{entry.band?.name ?? m.nav_allBands()}</span>
                    {#if entry.band?.is_demo}
                        <DemoTag class="shrink-0" />
                    {/if}
                    {#if entry.current}
                        <Check size={18} class="ml-auto shrink-0 text-primary-800-200" />
                    {/if}
                </a>
            {/snippet}
        </Menu.Item>
    {/each}
{/snippet}

<!-- Bottom bar, below 600. Its padding is the largest bottom inset. Its
     position follows the inset. So the bar keeps its size while the page
     scrolls (see `--sai-bottom-max` in app.css). -->
<nav
    use:navBarHeight
    data-nav="bar"
    class="fixed bottom-[var(--sai-bottom-gap)] inset-x-0 z-40 bg-surface-50-950 border-t border-surface-200-800 pt-1 pb-[var(--sai-bottom-max)] pl-[var(--sai-left)] pr-[var(--sai-right)] medium:hidden transition-transform duration-200 motion-reduce:transition-none"
    style:transform="translateY(clamp(0px, var(--keyboard-height), 100%))"
    style:view-transition-name="fanfaron-nav"
>
    <Navigation layout="bar" class="!bg-transparent !p-0 !overflow-visible grid {mobileColsClass} max-w-3xl mx-auto">
        <!-- First, apart from the sections: the band they belong to. It opens
             the list of the bands and selects nothing, so it has no pill. -->
        <!-- The logo fits the 22 px of an icon, give or take a pixel, so the
             labels stay on one line across the bar. In the aggregated scope
             the logos of the bands it covers overlap, as at the top of the rail. -->
        {#if bandEntryShown}
            <button
                type="button"
                class="flex flex-col items-center justify-center gap-1 p-1 text-xs"
                aria-haspopup="dialog"
                aria-label="{m.nav_bands()}, {scopeName}"
                onclick={openSwitcher}
            >
                <span class="nav-indicator relative flex h-[22px] items-center justify-center">
                    {#if !scopedBand}
                        {#if rosterFanfares.length > 0}
                            <BandStack bands={rosterFanfares} size={24} />
                        {:else}
                            <Globe size={22} />
                        {/if}
                    {:else}
                        <BandAvatar logo={scopedBand.logo} name={scopedBand.name} size={24} />
                    {/if}
                </span>
                <span data-scope="navigation" data-part="trigger-text" data-layout="bar">{m.nav_bands()}</span>
            </button>
        {/if}
        {#each mobileItems as item (item.href)}
            {@render navTrigger(item, '!px-1 !text-xs', true)}
        {/each}
        <button
            type="button"
            class="flex flex-col items-center justify-center gap-1 p-1 text-xs {moreActive ? '!text-primary-800-200' : ''}"
            onclick={openDrawer}
        >
            <span class="nav-indicator relative">
                {@render barPill(moreActive, 'more')}
                <Ellipsis size={22} />
                {@render iconBadge(moreBadge)}
                <!-- The drawer holds the getting started entry: a dot says so,
                     on the status colour, as a count would be on the error one. -->
                {#if startItem && moreBadge === 0}
                    <span aria-hidden="true" class="absolute -top-0.5 -right-1 size-2 rounded-full bg-secondary-500"></span>
                {/if}
            </span>
            <span data-scope="navigation" data-part="trigger-text" data-layout="bar">{m.nav_more()}</span>
        </button>
    </Navigation>
</nav>

<!-- Rail sidebar, from 600. It runs under the safe area on the left (a phone
     held sideways), as the top bars do: the content beside it sets
     --bleed-left to 0px, so they stop at it. -->
<nav
    bind:this={railEl}
    data-nav="rail"
    class="vt-rail hidden medium:block sticky z-40 -ml-[var(--sai-left)] pl-[var(--sai-left)] border-r border-surface-200-800 bg-surface-50-950 shrink-0"
    style:top="0"
    style:height="100vh"
    aria-label="Navigation"
>
    <Navigation layout="rail" class="!bg-transparent !h-full !overflow-y-auto">
        <Navigation.Header>
            <!-- The scope heads the rail: the band's logo, or the stack of the
                 bands the aggregated scope covers. The page headers drop their
                 logo from 600, so it shows once. With more than one band, it
                 opens a menu of the bands; otherwise it links nowhere, and
                 "Activity", just below, is the way home. Outside production,
                 the server's name sits under it, ringed in the rail's colour.
                 Its row is as tall as the pages' header bars (72px, from the
                 top of the rail: -mt-2 undoes the header's padding), so the
                 logo lines up with their titles and the tabs start below their
                 divider. -->
            <div class="-mt-2 h-18 flex items-center justify-center">
                {#if hasMultipleFanfares}
                    <Menu
                        open={bandMenuOpen}
                        onOpenChange={(details) => (bandMenuOpen = details.open)}
                        positioning={{ placement: 'right-start', gutter: 8 }}
                    >
                        <Tooltip label={m.common_switchBand()} placement="right">
                            <!-- The tooltip sits on a wrapper: on the button
                                 itself, its id would replace the menu's, and
                                 the menu would no longer find its anchor. The
                                 tooltip listens to focusin, so focus on the
                                 button still opens it. -->
                            {#snippet trigger(attrs)}
                                <span {...attrs} class="flex">
                                    <Menu.Trigger
                                        aria-label={m.common_switchBand()}
                                        class="relative flex rounded-full p-1 button-press"
                                    >
                                        {@render scopeLogo()}
                                    </Menu.Trigger>
                                </span>
                            {/snippet}
                        </Tooltip>
                        <Portal>
                            <Menu.Positioner class="z-50">
                                <Menu.Content class="outline-none">
                                    {@render bandMenuItems()}
                                </Menu.Content>
                            </Menu.Positioner>
                        </Portal>
                    </Menu>
                {:else}
                    {@render scopeLogo()}
                {/if}
            </div>
            {#each railItems as item (item.href)}
                {@render navTrigger(item, '', false)}
            {/each}
        </Navigation.Header>
        <Navigation.Footer class="!mt-auto">
            {#if startItem}
                <Navigation.TriggerAnchor
                    href={startItem.href}
                    class={isActive(startItem.href) ? '!text-primary-800-200' : ''}
                    aria-current={isActive(startItem.href) ? 'page' : undefined}
                >
                    <span class="nav-indicator relative">
                        {#if isActive(startItem.href)}
                            {@render navPill()}
                        {/if}
                        <ListChecks size={22} />
                        <span aria-hidden="true" class="absolute -top-1.5 -right-3.5 min-w-[26px] h-[18px] px-1 flex items-center justify-center rounded-full bg-secondary-500 text-white text-[10px] font-bold leading-none">{startItem.count}</span>
                    </span>
                    <Navigation.TriggerText>{m.gettingStarted_title()}<span class="sr-only">, {startItem.progress}</span></Navigation.TriggerText>
                </Navigation.TriggerAnchor>
                <hr class="border-surface-200-800 mx-3 my-1" />
            {/if}
            {#if hasMultipleFanfares}
                <!-- Only when the rail has the room: the menu on the logo lists
                     the bands too. Folded rather than removed, so their height
                     is still known when the window grows again. -->
                <div class={bandsFit ? '' : 'invisible h-0 overflow-hidden'}>
                    <div data-rail-bands>
                        {#each bandEntries as entry (entry.scope)}
                            <!-- The rail is too narrow for the full name of the
                                 aggregated scope: it shows the short one, and
                                 says the full one to a screen reader. -->
                            <Navigation.TriggerAnchor
                                href={entry.href}
                                class={entry.current ? '!text-primary-800-200' : ''}
                                aria-current={entry.current ? 'page' : undefined}
                                aria-label={entry.band ? undefined : m.nav_allBands()}
                            >
                                <span class="nav-indicator relative">
                                    {#if entry.current}
                                        {@render navPill()}
                                    {/if}
                                    {#if entry.band}
                                        <BandAvatar logo={entry.band.logo} name={entry.band.name} size={28} />
                                        {#if entry.band.is_demo}
                                            <DemoTag class="separator-ring absolute -bottom-2.5 left-1/2 -translate-x-1/2" />
                                        {/if}
                                    {:else}
                                        <Globe size={22} />
                                    {/if}
                                </span>
                                <Navigation.TriggerText>{entry.band?.name ?? m.nav_allBandsShort()}</Navigation.TriggerText>
                            </Navigation.TriggerAnchor>
                        {/each}
                    </div>
                </div>
            {/if}
            <!-- One settings menu for the account and every band, behind the
                 musician's own picture. -->
            <Navigation.TriggerAnchor
                href="/settings"
                class={settingsActive ? '!text-primary-800-200' : ''}
                aria-current={settingsActive ? 'page' : undefined}
            >
                <span class="nav-indicator relative">
                    {#if settingsActive}
                        {@render navPill()}
                    {/if}
                    {@render userAvatar(22)}
                </span>
                <Navigation.TriggerText>{m.settings_heading()}</Navigation.TriggerText>
            </Navigation.TriggerAnchor>
        </Navigation.Footer>
    </Navigation>
</nav>

<!-- Mobile "More" drawer: the settings, Announcements and Expenses. A sheet
     like the others: focus trap, Escape, back. -->
<Sheet bind:open={drawerOpen} bleed>
    <!-- The sheet has no visible heading: its rows say what it holds. -->
    <Dialog.Title class="sr-only">{m.nav_more()}</Dialog.Title>
    <!-- The settings menu, which holds sign out and About too (as the rail's
         foot does). -->
    <a
        href="/settings"
        onclick={() => { drawerOpen = false; }}
        class="flex items-center gap-3 px-4 py-3 hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors"
    >
        {@render userAvatar(40)}
        <!-- Says where the link goes, then which account is signed in. -->
        <span class="flex-1 min-w-0">
            <span class="block truncate font-semibold">{m.settings_heading()}</span>
            {#if userLabel}
                <span class="block truncate text-sm text-surface-600-400">{userLabel}</span>
            {/if}
        </span>
        <ChevronRight size={18} class="text-surface-500 shrink-0" />
    </a>

    {#if startItem}
        <!-- Set apart on a tint: it goes away once the band is started. -->
        <a
            href={startItem.href}
            onclick={() => { drawerOpen = false; }}
            class="mx-2 my-1 flex items-center gap-3 px-2 py-3 rounded-2xl bg-primary-50-950 hover:bg-primary-100-900 active:bg-primary-200-800 transition-colors"
        >
            <span class="w-10 h-10 rounded-full bg-primary-200-800 flex items-center justify-center shrink-0">
                <ListChecks size={20} />
            </span>
            <span class="flex-1 min-w-0">
                <span class="block truncate">{m.gettingStarted_title()}</span>
                <span class="block truncate text-sm text-surface-600-400">{startItem.band} · {startItem.progress}</span>
            </span>
            <ChevronRight size={18} class="text-surface-500 shrink-0" />
        </a>
    {/if}

    {#if !sectionsBlocked}
    <!-- Sections tied to the active scope (current band, or all bands), when
         the band uses any of them. -->
    {#if sectionOn('announcements') || sectionOn('expenses')}
        <h2 class="text-xs font-semibold uppercase tracking-wider text-surface-600-400 px-4 pt-3 pb-1">{scopeName}</h2>
    {/if}
    {#if sectionOn('announcements')}
    <a
        href={announcementsItem.href}
        onclick={() => { drawerOpen = false; }}
        class="flex items-center gap-3 px-4 py-3 hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors {isActive(announcementsItem.href) ? 'text-primary-800-200' : ''}"
    >
        <span class="w-10 h-10 rounded-full bg-surface-300-700 flex items-center justify-center shrink-0">
            <Megaphone size={20} />
        </span>
        <span class="flex-1 min-w-0 truncate">{announcementsItem.label}</span>
        {#if announcementsItem.badge > 0}
            <span class="min-w-[18px] h-[18px] px-1 flex items-center justify-center rounded-full bg-error-500 text-white text-[10px] font-bold shrink-0">
                {announcementsItem.badge > 99 ? '99+' : announcementsItem.badge}
            </span>
        {/if}
    </a>
    {/if}
    {#if sectionOn('expenses')}
    <a
        href={expensesItem.href}
        onclick={() => { drawerOpen = false; }}
        class="flex items-center gap-3 px-4 py-3 hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors {isActive(expensesItem.href) ? 'text-primary-800-200' : ''}"
    >
        <span class="w-10 h-10 rounded-full bg-surface-300-700 flex items-center justify-center shrink-0">
            <ReceiptEuro size={20} />
        </span>
        <span class="flex-1 min-w-0 truncate">{expensesItem.label}</span>
        {#if expensesItem.badge > 0}
            <span class="min-w-[18px] h-[18px] px-1 flex items-center justify-center rounded-full bg-error-500 text-white text-[10px] font-bold shrink-0">
                {expensesItem.badge > 99 ? '99+' : expensesItem.badge}
            </span>
        {/if}
    </a>
    {/if}
    {/if}
</Sheet>

<ScopeSwitcher {fanfares} {scope} />

<style>
    /* Press state layer, sized like the active pill and tinted with the content
       colour. It comes on with no delay — touch feedback under 100ms is what
       makes a tap feel direct — and only the release is eased. Skeleton kills
       the native tap highlight, so this is the only press affordance. */
    .nav-indicator::before {
        content: '';
        position: absolute;
        inset: -4px -16px;
        z-index: -1;
        border-radius: 9999px;
        background-color: currentColor;
        opacity: 0;
        transition: opacity 200ms ease-out;
    }

    /* An active rail entry drops its state layer: pressing it deepens the
       pill instead. */
    .nav-indicator:has(.rail-pill)::before {
        content: none;
    }

    /* :active lands on the anchor or button, never on the indicator itself. */
    :global(a:active) .nav-indicator::before,
    :global(button:active) .nav-indicator::before {
        opacity: 0.12;
        transition-duration: 0s;
    }

    /* The shape and colour of a pill. Its motion depends on where it sits. */
    .nav-pill {
        position: absolute;
        inset: -4px -16px;
        z-index: -1;
        border-radius: 9999px;
        background-color: var(--color-primary-500);
        pointer-events: none;
    }

    .rail-pill {
        opacity: 0.15;
        transition: opacity 200ms ease-out;
    }

    :global(a:active) .rail-pill,
    :global(button:active) .rail-pill {
        opacity: 0.28;
        transition-duration: 0s;
    }

    /* MD3 active indicator (Material Components' NavigationBarItemView): the
       width goes from 40% to full over motionDurationLong2 on the emphasized
       curve. It fades in over the first fifth, and out over the last fifth. */
    /* A name for each pill: a view transition animates it from its size
       before the page froze (view-transitions.css). Fixed names rather than
       `match-element`: before Chrome 137 and Safari 18.4, that keyword is a
       plain name, and the same name on every pill cancels the transition. */
    .pill-activity {
        view-transition-name: fanfaron-pill-activity;
    }

    .pill-events {
        view-transition-name: fanfaron-pill-events;
    }

    .pill-partitions {
        view-transition-name: fanfaron-pill-partitions;
    }

    .pill-more {
        view-transition-name: fanfaron-pill-more;
    }

    .bar-pill {
        opacity: 0;
        transform: scaleX(0.4);
        transition:
            transform 500ms var(--md-emphasized),
            opacity 100ms linear 400ms;
    }

    .bar-pill.on {
        opacity: 0.15;
        transform: none;
        transition:
            transform 500ms var(--md-emphasized),
            opacity 100ms linear;
    }

    /* A press on a bar tab shows its pill, lighter, in place of the grey: one
       shape and one colour from the finger down to the new page. If the press
       is cancelled, the pill fades. "More" opens a drawer and selects
       nothing, so it keeps the grey.

       The pill grows only once its tab is selected, as in MD3. A pill that
       grew under the finger was cut short by the freeze of the view
       transition, then jumped ahead (view-transitions.css). */
    :global(a) .nav-indicator:has(.bar-pill)::before {
        content: none;
    }

    :global(a:active) .bar-pill:not(.on) {
        opacity: 0.1;
        transition: opacity 100ms linear;
    }

    /* On the active tab, a press deepens the pill instead of adding grey. */
    :global(a:active) .nav-indicator:has(.bar-pill.on)::before,
    :global(button:active) .nav-indicator:has(.bar-pill.on)::before {
        opacity: 0;
    }

    /* Only the opacity is instant: a tab that turns on while still pressed
       must still grow. */
    :global(a:active) .bar-pill.on,
    :global(button:active) .bar-pill.on {
        opacity: 0.28;
        transition:
            transform 500ms var(--md-emphasized),
            opacity 0s;
    }

    @media (prefers-reduced-motion: reduce) {
        .nav-indicator::before,
        .rail-pill,
        .bar-pill,
        .bar-pill.on,
        :global(a:active) .bar-pill.on,
        :global(button:active) .bar-pill.on,
        :global(a:active) .bar-pill:not(.on) {
            transition: none;
        }
    }
</style>
