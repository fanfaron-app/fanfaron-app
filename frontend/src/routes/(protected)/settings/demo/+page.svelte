<script lang="ts">
import { FlaskConical } from '@lucide/svelte';
import { Switch } from '@skeletonlabs/skeleton-svelte';
import { get } from 'svelte/store';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import PageHeader from '#lib/components/PageHeader.svelte';
import {
    activateDemo,
    deleteDemo,
    demoBand,
    demoErrorMessage,
    demoHref,
    resetDemo,
} from '#lib/demo.ts';
import { homeHref } from '#lib/nav.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { userFanfares } from '#lib/stores/auth.ts';
import { goto } from '$app/navigation';

const demo = $derived(demoBand($userFanfares));
// What runs, to say so in place of the state.
let busy = $state<'building' | 'deleting' | null>(null);
let error = $state('');
let confirmOff = $state(false);
let confirmStartOver = $state(false);
// The switch keeps a state of its own once clicked. Remounting it puts it
// back on the account's band after a cancel or a failure.
let switchKey = $state(0);

const status = $derived(
    busy === 'building'
        ? m.demo_opening()
        : busy === 'deleting'
          ? m.demo_deleting()
          : demo
            ? m.demo_stateOn()
            : m.demo_stateOff(),
);

/** Run a demo action on this page, keeping its error to show. */
async function run(action: () => Promise<void>, what: 'building' | 'deleting') {
    if (blockedOffline()) {
        // Nothing happened: the switch goes back to the account's band.
        switchKey += 1;
        return;
    }
    error = '';
    busy = what;
    try {
        await action();
    } catch (err) {
        error = demoErrorMessage(err);
    } finally {
        busy = null;
        switchKey += 1;
    }
}

/** Delete the demo. An account left with no band has no navigation, so it
 *  goes home: its invitations, or the choice of how to start. */
async function turnOff() {
    await deleteDemo();
    const bands = get(userFanfares).filter((f) => !f.is_pending);
    if (bands.length === 0) await goto(homeHref(bands));
}

/** Turn the demo on at once; turning it off deletes it, so it asks first. */
function toggle({ checked }: { checked: boolean }) {
    if (checked) {
        run(activateDemo, 'building');
    } else {
        confirmOff = true;
    }
}
</script>

<svelte:head>
	<title>{m.demo_profileEntry()} - {m.settings_heading()} - Fanfaron.app</title>
</svelte:head>

<PageHeader title={m.demo_profileEntry()} backHref="/settings" />

<div class="space-y-5">
	<!-- The switch reads the band from the account: it flips once the server
	     has built or deleted the demo, not on the click. -->
	{#key switchKey}
	<Switch
		checked={!!demo}
		disabled={busy !== null}
		onCheckedChange={toggle}
		class="card preset-outlined-surface-200-800 p-3 flex items-center gap-3"
	>
		<span aria-hidden="true" class="size-10 shrink-0 rounded-lg bg-secondary-100-900 text-secondary-800-200 flex items-center justify-center">
			<FlaskConical size={20} />
		</span>
		<span class="flex-1 min-w-0">
			<Switch.Label class="block text-sm font-semibold">{m.demo_profileEntry()}</Switch.Label>
			<span class="block text-sm text-surface-600-400">{status}</span>
		</span>
		<Switch.Control>
			<Switch.Thumb />
		</Switch.Control>
		<Switch.HiddenInput />
	</Switch>
	{/key}

	{#if error}
		<p class="text-sm text-error-600-400" role="alert">{error}</p>
	{/if}

	<!-- Hidden while the demo is rebuilt or deleted: the link would lead to a
	     band about to go. -->
	{#if demo && busy === null}
		<div class="flex flex-wrap gap-2">
			<a href={demoHref(demo.slug)} class="btn preset-filled-primary-500">{m.demo_goTo()}</a>
			<button type="button" class="btn hover:preset-tonal" disabled={busy !== null} onclick={() => (confirmStartOver = true)}>
				{m.demo_startOver()}
			</button>
		</div>
	{/if}

	<div class="space-y-2 text-sm text-surface-600-400">
		<p>{m.demo_paneWhat()}</p>
		<p>{m.demo_paneFictional()}</p>
		<p>{m.demo_paneLifetime()}</p>
	</div>
</div>

<ConfirmDialog
	bind:open={confirmOff}
	description={m.demo_deactivateConfirm()}
	confirmLabel={m.demo_deactivate()}
	onConfirm={() => run(turnOff, 'deleting')}
	onCancel={() => (switchKey += 1)}
/>
<ConfirmDialog
	bind:open={confirmStartOver}
	description={m.demo_startOverConfirm()}
	confirmLabel={m.demo_startOver()}
	confirmClass="btn preset-filled-primary-500"
	onConfirm={() => run(resetDemo, 'building')}
/>
