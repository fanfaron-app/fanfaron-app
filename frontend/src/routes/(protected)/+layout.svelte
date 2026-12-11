<script lang="ts">
import { onMount } from 'svelte';
import { onAppResume } from '#lib/capacitor-app.ts';
import AppNav from '#lib/components/AppNav.svelte';
import EdgeBackGesture from '#lib/components/EdgeBackGesture.svelte';
import SignedInAs from '#lib/components/SignedInAs.svelte';
import { resolveScope } from '#lib/nav.ts';
import { reconcile } from '#lib/offline/library.ts';
import { userFanfares } from '#lib/stores/auth.ts';
import { badges } from '#lib/stores/badges.ts';
import { offline } from '#lib/stores/network.ts';
import { page } from '$app/state';

const { children } = $props();

const activeFanfares = $derived($userFanfares.filter((f) => !f.is_pending));
const scope = $derived(resolveScope(page.url.pathname, activeFanfares));
// The navigation leads to the settings, and the settings to sign out. Without
// a band there is no navigation, so every screen carries the way out instead.
// The settings page has its own.
const hasNav = $derived(activeFanfares.length > 0);
const onSettings = $derived(
    page.url.pathname === '/settings' ||
        page.url.pathname.startsWith('/settings/'),
);
// The identity step too, whatever the navigation: until a name is set, every
// link in it leads back to that step, the settings included.
const showAccount = $derived(
    (!hasNav || page.url.pathname === '/welcome') && !onSettings,
);

// The two moments a stalled library sync deserves another go, watched from the
// one layout that stays mounted for the whole session rather than from the
// partitions section. A pass gives up file by file on a bad link, and the only
// thing that used to restart it was walking back into that one screen — so the
// sheet music finished downloading if, and only if, the musician happened to go
// looking for it. reconcile() is a no-op unless a library is actually kept.
//
// The aggregated scope has no band to sync: it is not a fanfare.
const syncSlug = $derived(scope === 'all' ? null : scope);

let wasOffline = false;
$effect(() => {
    if (syncSlug && wasOffline && !$offline) reconcile(syncSlug);
    wasOffline = $offline;
});

onMount(() => {
    badges.refresh();
    return onAppResume(() => {
        if (syncSlug) reconcile(syncSlug);
    });
});
</script>

<EdgeBackGesture />

<!-- The rail sits beside the content from `medium` up, which is a different
     question from how many panes that content then splits into: between 600 and
     840 there is a rail and a single pane. -->
<div class={hasNav ? 'medium:flex' : 'flex min-h-svh flex-col'}>
	{#if hasNav}
		<AppNav fanfares={activeFanfares} {scope} />
	{/if}
	<!-- From 600 the rail holds the left edge: the top bars stop at it. -->
	<div class="flex-1 min-w-0 {hasNav ? 'medium:[--bleed-left:0px]' : ''}">
		{@render children()}
	</div>
	{#if showAccount}
		<SignedInAs />
	{/if}
</div>
