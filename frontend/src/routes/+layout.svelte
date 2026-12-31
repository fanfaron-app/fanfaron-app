<script lang="ts">
import { Toast } from '@skeletonlabs/skeleton-svelte';
import { QueryClientProvider } from '@tanstack/svelte-query';
import { SvelteQueryDevtools } from '@tanstack/svelte-query-devtools';
import { onMount, tick } from 'svelte';
import { markAppStarted } from '#lib/app-started.ts';
import { setupAppLinks } from '#lib/capacitor-app-links.ts';
import { setupKeyboardListeners } from '#lib/capacitor-keyboard.ts';
import { setupNetworkListener } from '#lib/capacitor-network.ts';
import { setupSystemBars } from '#lib/capacitor-system-bars.ts';
import LinearProgress from '#lib/components/LinearProgress.svelte';
import MaintenanceScreen from '#lib/components/MaintenanceScreen.svelte';
import OutdatedScreen from '#lib/components/OutdatedScreen.svelte';
import PullToRefresh from '#lib/components/PullToRefresh.svelte';
import { linkManifest } from '#lib/manifest-link.ts';
import { setupNotificationTaps } from '#lib/notification-taps.ts';
import * as m from '#lib/paraglide/messages.js';
import { getLocale } from '#lib/paraglide/runtime.js';
import { queryClient } from '#lib/query.ts';
import { startReachabilityProbe } from '#lib/reachability.ts';
import { followUpdate, registerServiceWorker } from '#lib/service-worker.ts';
import { navProgress } from '#lib/stores/navProgress.svelte.ts';
import {
    clientOutdated,
    connected,
    maintenance,
    setConnected,
} from '#lib/stores/network.ts';
import { followOtherTabsTheme } from '#lib/theme.ts';
import { toaster } from '#lib/toast.ts';
import { navigateWithTransition } from '#lib/view-transition.ts';
import { dev } from '$app/env';
import { afterNavigate, onNavigate, refreshAll } from '$app/navigation';
import { navigating, updated } from '$app/state';
import '../app.css';

let { children } = $props();
let wasDisconnected = false;
// The toasts mount once the first render is done. Their group calls flushSync
// as it starts, and a flushSync during a render loses the updates the page
// made in that render: a reader opened by a ?read=1 link showed an empty
// dialog. Toasts sent before then still show, as the group reads the store
// when it starts.
// Zag stops calling flushSync in @zag-js/svelte 1.50.0
// (https://github.com/chakra-ui/zag/issues/3838). Skeleton 5.0.7 pins 1.49.0:
// drop this once Skeleton ships 1.50.0 or later.
let toastsReady = $state(false);

$effect(() => {
    const locale = getLocale();
    document.documentElement.lang = locale;
    linkManifest(locale);
});

onMount(() => {
    void tick().then(() => {
        toastsReady = true;
    });
    markAppStarted();
    setupSystemBars();
    setupKeyboardListeners();
    setupNetworkListener(setConnected);
    setupAppLinks();
    setupNotificationTaps();
    registerServiceWorker();
    const stopProbe = startReachabilityProbe({ onRecovery: revalidate });
    const stopTheme = followOtherTabsTheme();
    return () => {
        stopProbe();
        stopTheme();
    };
});

// SvelteKit polls for a new version every hour and when the tab comes back.
// Once it sees one, look for the new service worker, which offers the reload.
$effect(() => {
    if (updated.current) return followUpdate();
});

/** Reload the queries on screen and every load, for pages drawn from the
 *  offline cache. */
function revalidate(): void {
    // Queries first (marks them stale), then the loaders: pages that still
    // read `data.x` from a load only refresh on refreshAll, and their
    // queryClient.query would otherwise be served the entry it just cached.
    // Only the queries on screen: the others refresh once stale, when next
    // shown.
    queryClient.invalidateQueries({ type: 'active' });
    refreshAll();
}

// Revalidate cached data when connectivity comes back, and only on the two
// signals that prove it: the OS reporting the network back, or the reachability
// probe finding the server again. Not on any fetch that happens to succeed: a
// succeeding fetch is inferred, and while the link is dropping it flickers.
// Each flicker used to fire this whole block, whose requests failed and left
// the app on the offline error screen. See the note on the two signals in
// `stores/network.ts`.
$effect(() => {
    const isConnected = $connected;
    if (wasDisconnected && isConnected) revalidate();
    wasDisconnected = !isConnected;
});

afterNavigate((navigation) => {
    if (navigation.type === 'enter') return;
    // Only the query changed, as when a filter is ticked: the user stays on
    // the page and keeps the focus where it is.
    if (navigation.from?.url?.pathname === navigation.to?.url?.pathname) return;
    const autofocusEl = document.querySelector<HTMLElement>('[autofocus]');
    (autofocusEl ?? document.getElementById('main-content'))?.focus();
});

onNavigate(navigateWithTransition);
</script>

<QueryClientProvider client={queryClient}>
<a href="#main-content" class="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-[70] focus:btn focus:preset-filled-primary-500">
    {m.common_skipToContent()}
</a>

<!-- A navigation that waits: the code of a page, or a load that still waits
     for its data. LinearProgress shows after 200 ms only. -->
{#if navigating.to && !navProgress.silent}
    <div class="fixed top-0 inset-x-0 z-[60]" style:padding-top="var(--sai-top)">
        <LinearProgress />
    </div>
{/if}

<PullToRefresh />
<div id="main-content" tabindex="-1" class="outline-none" inert={$maintenance || $clientOutdated}>
    {@render children()}
</div>

{#if toastsReady}
<Toast.Group {toaster}>
    {#snippet children(toast)}
        <Toast {toast}>
            <Toast.Message>
                <Toast.Description>{toast.description}</Toast.Description>
            </Toast.Message>
            {#if toast.action}
                <Toast.ActionTrigger class="btn btn-sm preset-tonal">
                    {toast.action.label}
                </Toast.ActionTrigger>
            {/if}
            <Toast.CloseTrigger />
        </Toast>
    {/snippet}
</Toast.Group>
{/if}

{#if $maintenance}
    <MaintenanceScreen />
{:else if $clientOutdated}
    <OutdatedScreen />
{/if}

{#if dev}
    <SvelteQueryDevtools />
{/if}
</QueryClientProvider>
