<script lang="ts">
import { Capacitor } from '@capacitor/core';
import { CalendarCheck, Copy, ExternalLink } from '@lucide/svelte';
import { tick } from 'svelte';
import SegmentedChoice from '#lib/components/SegmentedChoice.svelte';
import * as m from '#lib/paraglide/messages.js';
import { toaster } from '#lib/toast.ts';

interface Feed {
    label: string;
    url: string;
}

interface Props {
    /** The feeds to choose from: all the events, then the confirmed ones. */
    feeds: Feed[];
}

const { feeds }: Props = $props();

// The address is not shown: nobody reads it, and it is a secret of its own.
// The musician picks which events, then how to subscribe.
let chosen = $state(0);
const feed = $derived(feeds[chosen] ?? feeds[0]);

// A webcals: address asks the device for its calendar app, whichever it is,
// and the app offers to subscribe. The s asks for TLS: under plain webcal:
// some apps call http, and the secret token goes out in clear before the
// redirect. Nothing standard covers every Android calendar, hence the copy
// and the help under it.
const webcalUrl = $derived(feed.url.replace(/^https?:\/\//, 'webcals://'));

// An app that subscribes is only worth naming where it runs: in the Android
// app, or in a browser on Android.
const android =
    Capacitor.getPlatform() === 'android' ||
    (typeof navigator !== 'undefined' && /Android/.test(navigator.userAgent));

// Shown only when the browser refuses to copy, so it can be copied by hand.
let manualCopy = $state(false);
let field: HTMLInputElement | undefined = $state();

/** Copy the address of the chosen feed, or show it selected when the
 *  browser refuses. */
async function copyAddress() {
    try {
        await navigator.clipboard.writeText(feed.url);
        manualCopy = false;
        toaster.success({ description: m.calendar_copied() });
    } catch {
        manualCopy = true;
        await tick();
        field?.select();
        toaster.error({ description: m.calendar_copyFailed() });
    }
}

const rowClass =
    'w-full flex items-center gap-4 min-h-16 px-4 py-2 text-left hover:bg-surface-100-900 active:bg-surface-200-800 transition-colors';
</script>

<div class="space-y-4">
	{#if feeds.length > 1}
		<SegmentedChoice
			label={m.calendar_feedChoice()}
			options={feeds.map((f, i) => ({ value: String(i), label: f.label }))}
			value={String(chosen)}
			onchange={(value) => {
				chosen = Number(value);
				manualCopy = false;
			}}
		/>
	{/if}

	<nav aria-label={m.calendar_subscribe()} class="card preset-outlined-surface-500 overflow-hidden divide-y divide-surface-200-800">
		<a href={webcalUrl} class={rowClass}>
			<CalendarCheck size={22} class="shrink-0 text-surface-600-400" />
			<span class="flex-1 min-w-0">
				<span class="block">{m.calendar_openInCalendar()}</span>
				<span class="block text-xs text-surface-600-400">{m.calendar_openInCalendarHint()}</span>
			</span>
			<ExternalLink size={16} class="shrink-0 text-surface-400" />
		</a>
		<button
			type="button"
			class={rowClass}
			aria-label={m.calendar_copyFeed({ feed: feed.label })}
			onclick={copyAddress}
		>
			<Copy size={22} class="shrink-0 text-surface-600-400" />
			<span class="flex-1 min-w-0">
				<span class="block">{m.calendar_copyAddress()}</span>
				<span class="block text-xs text-surface-600-400">{m.calendar_copyAddressHint()}</span>
			</span>
		</button>
	</nav>

	<!-- The link to the app sits in the message: static text, nothing to escape. -->
	<p class="text-xs text-surface-600-400">
		{m.calendar_subscribeHelp()}
		{#if android}{@html m.calendar_subscribeHelpAndroid()}{/if}
	</p>

	{#if manualCopy}
		<input
			bind:this={field}
			type="text"
			class="input"
			readonly
			aria-label={feed.label}
			value={feed.url}
		/>
	{/if}
</div>
