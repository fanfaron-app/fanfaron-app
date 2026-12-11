<script lang="ts">
import {
    ArrowLeft,
    Compass,
    House,
    RefreshCw,
    TriangleAlert,
    WifiOff,
} from '@lucide/svelte';
import StatusScreen from '#lib/components/StatusScreen.svelte';
import { displayLocale } from '#lib/format.ts';
import { errorBackHref } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { offline } from '#lib/stores/network.ts';
import { version } from '$app/env';
import { page } from '$app/state';

// Three cases, each with its own way out.
//
// Offline covers: a failed fetch flipped the store, or a load() threw 503 with
// nothing cached. The store is the only reading of connectivity here, and
// LoadFailure makes the same choice for the same reason: a second reading taken
// on the spot answers for itself and nothing ever corrects it. The page comes
// back by itself when the network does, so leaving is the main action and
// reloading, which loses the state and fails again, comes second.
//
// A 404 is a dead link: retrying the same address cannot help.
//
// Everything else is an error of unknown cause — a 500, a 403, a component that
// threw — so that branch names no cause. It shows the status, the one thing
// worth quoting in a report.
const showOffline = $derived($offline || page.status === 503);
const notFound = $derived(!showOffline && page.status === 404);

// Never the URL we are on: it has just failed. See errorBackHref. A 404 goes
// home instead: when the band itself is what is missing, its lists are missing
// too, and "back" would land on the same page.
const back = $derived(notFound ? '/' : errorBackHref(page.url.pathname));

// What someone reporting the problem can quote. Kit keeps this component
// across errors, so it is taken again for each one.
const when = $derived.by(() => {
    void page.url;
    void page.status;
    return new Date().toLocaleString(displayLocale(), {
        dateStyle: 'medium',
        timeStyle: 'short',
    });
});
</script>

<svelte:head>
	<title>{m.error_title()}</title>
</svelte:head>

{#snippet backLink(primary: boolean)}
	<a
		href={back}
		class={[
			'btn h-12 rounded-full',
			primary ? 'preset-filled-primary-500' : 'preset-outlined-surface-200-800',
		]}
	>
		{#if back === '/'}
			<House size={20} aria-hidden="true" />
			{m.errorPage_home()}
		{:else}
			<ArrowLeft size={20} aria-hidden="true" />
			{m.common_back()}
		{/if}
	</a>
{/snippet}

{#snippet retryButton(primary: boolean)}
	<button
		type="button"
		class={[
			'btn h-12 rounded-full',
			primary ? 'preset-filled-primary-500' : 'preset-outlined-surface-200-800',
		]}
		onclick={() => location.reload()}
	>
		<RefreshCw size={20} aria-hidden="true" />
		{m.error_retry()}
	</button>
{/snippet}

<div class="min-h-screen flex items-center justify-center p-6 bg-surface-50-950">
	{#if showOffline}
		<StatusScreen
			icon={WifiOff}
			tone="secondary"
			title={m.errorPage_offlineHeading()}
			message={m.errorPage_offlineMessage()}
		>
			{#snippet actions()}
				{@render backLink(true)}
				{@render retryButton(false)}
			{/snippet}
			<p class="text-sm text-surface-600-400">{m.errorPage_offlineKept()}</p>
		</StatusScreen>
	{:else if notFound}
		<StatusScreen
			icon={Compass}
			tone="neutral"
			title={m.errorPage_notFoundHeading()}
			message={m.errorPage_notFoundMessage()}
		>
			{#snippet actions()}
				{@render backLink(true)}
			{/snippet}
		</StatusScreen>
	{:else}
		<StatusScreen
			icon={TriangleAlert}
			tone="primary"
			title={m.errorPage_failedHeading()}
			message={m.errorPage_failedMessage()}
		>
			{#snippet actions()}
				{@render retryButton(true)}
				{@render backLink(false)}
			{/snippet}
			<details class="w-full text-sm text-surface-600-400">
				<summary class="cursor-pointer py-3">
					{m.errorPage_details({ status: page.status })}
				</summary>
				<p class="rounded-container bg-surface-100-900 px-4 py-3 text-left font-mono text-xs text-surface-700-300 break-all">
					{page.url.pathname}<br />
					{m.errorPage_detailsWhen({ when, version })}
				</p>
			</details>
		</StatusScreen>
	{/if}
</div>
