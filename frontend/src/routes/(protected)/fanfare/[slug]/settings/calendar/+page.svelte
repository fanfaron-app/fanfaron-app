<script lang="ts">
import {
    CalendarCheck,
    ChevronRight,
    Copy,
    RotateCcwKey,
} from '@lucide/svelte';
import { createMutation } from '@tanstack/svelte-query';
import { tick } from 'svelte';
import CalendarSubscribe from '#lib/components/CalendarSubscribe.svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import { writeErrorMessage } from '#lib/errors.ts';
import { thenNext, writeJson } from '#lib/mutations/write.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { qk } from '#lib/query.ts';
import { toaster } from '#lib/toast.ts';
import { refreshAll } from '$app/navigation';
import { page } from '$app/state';

const { data } = $props();

const slug = $derived(page.params.slug as string);

let confirming = $state(false);

const feeds = $derived([
    { label: m.calendar_allEvents(), url: data.fanfare.calendar_url },
    {
        label: m.calendar_confirmedOnly(),
        url: data.fanfare.calendar_confirmed_url,
    },
]);

// The feed URLs come from the band context, which carries the member's token.
// The addresses are not shown, so a toast says it worked.
const resetMutation = createMutation(() => {
    const next = thenNext([qk.fanfare(slug)], () => refreshAll());
    return {
        ...next,
        mutationFn: () =>
            writeJson('POST', `/api/fanfare/${slug}/calendar/regenerate`),
        // The toast waits for the new addresses: until then the page still
        // links to the old ones, which no longer answer.
        onSuccess: async (answer: unknown) => {
            await next.onSuccess(answer);
            toaster.success({ description: m.calendar_resetLinksDone() });
        },
        onError: (err: Error) => {
            toaster.error({
                description: writeErrorMessage(
                    err,
                    m.calendar_resetLinksFailed,
                ),
            });
        },
    };
});

/** Mint a new feed token for this member, then re-read the URLs it appears in. */
function resetLinks() {
    if (resetMutation.isPending || blockedOffline()) return;
    resetMutation.mutate();
}

// --- The band's public calendar, for its website ---

// Shown only when the browser refuses to copy, so it can be copied by hand.
let publicManualCopy = $state(false);
let publicField: HTMLInputElement | undefined = $state();

/** Copy the public address, or show it selected when the browser refuses. */
async function copyPublic() {
    try {
        await navigator.clipboard.writeText(data.fanfare.public_calendar_url);
        publicManualCopy = false;
        toaster.success({ description: m.calendar_copied() });
    } catch {
        publicManualCopy = true;
        await tick();
        publicField?.select();
        toaster.error({ description: m.calendar_copyFailed() });
    }
}
</script>

<svelte:head>
	<title>{m.calendar_heading()} - {data.fanfare.name} - Fanfaron</title>
</svelte:head>

<!-- Resetting is rare and ends every subscription: an action of the page,
     behind a confirmation, rather than a button among the addresses. -->
<PageHeader
	title={m.calendar_heading()}
	backHref={`/fanfare/${slug}/settings`}
	actions={[
		{
			icon: RotateCcwKey,
			label: m.calendar_resetLinks(),
			onclick: () => (confirming = true),
			opensDialog: true,
			allowedWhenReadOnly: true,
		},
	]}
/>

<section class="space-y-6">
	<p class="text-sm text-surface-500">{m.calendar_hint()}</p>

	<CalendarSubscribe {feeds} />

	<!-- The band's public calendar, for its website: the same address for
	     every member, meant to be published. A band context cached before
	     the public calendar has no address. -->
	{#if data.fanfare.public_calendar_url}
	<section class="space-y-3">
		<div>
			<h2 class="text-sm font-semibold">{m.calendar_publicFeed()}</h2>
			<p class="text-sm text-surface-500">{m.calendar_publicFeedHint()}</p>
		</div>
		<button
			type="button"
			class="card preset-outlined-surface-500 w-full flex items-center gap-3 min-h-14 px-4 py-2 text-left hover:bg-surface-100-900 active:bg-surface-200-800 transition-colors"
			onclick={copyPublic}
		>
			<Copy size={22} class="shrink-0 text-surface-600-400" />
			<span class="flex-1 min-w-0">{m.calendar_copyPublic()}</span>
		</button>
		{#if publicManualCopy}
			<input
				bind:this={publicField}
				type="text"
				class="input"
				readonly
				aria-label={m.calendar_publicFeed()}
				value={data.fanfare.public_calendar_url}
			/>
		{/if}
	</section>
	{/if}

	<!-- The account's own feed gathers the events answered present to, from
	     every band: the narrower choice, so the page leads to it. -->
	<section class="space-y-3">
		<div>
			<h2 class="text-sm font-semibold">{m.calendar_personalFeed()}</h2>
			<p class="text-sm text-surface-500">{m.calendar_personalFeedHint()}</p>
		</div>
		<a
			href="/settings/calendar"
			class="card preset-outlined-surface-500 flex items-center gap-3 min-h-14 px-4 py-2 hover:bg-surface-100-900 active:bg-surface-200-800 transition-colors"
		>
			<CalendarCheck size={22} class="shrink-0 text-surface-600-400" />
			<span class="flex-1 min-w-0">{m.calendar_personalFeedLink()}</span>
			<ChevronRight size={16} class="shrink-0 text-surface-400" />
		</a>
	</section>
</section>

<ConfirmDialog
	bind:open={confirming}
	title={m.calendar_resetLinksTitle()}
	description={m.calendar_resetLinksBody()}
	confirmLabel={m.calendar_resetLinks()}
	onConfirm={resetLinks}
/>
