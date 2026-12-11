<script lang="ts">
import { EllipsisVertical, FlaskConical } from '@lucide/svelte';
import { Menu, Portal } from '@skeletonlabs/skeleton-svelte';
import ConfirmDialog from '#lib/components/ConfirmDialog.svelte';
import {
    createBandHref,
    demoErrorMessage,
    leaveDemo,
    mayCreateBand,
    startDemoOver,
} from '#lib/demo.ts';
import { blockedOffline } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { currentUser, userFanfares } from '#lib/stores/auth.ts';

let confirmStartOver = $state(false);
let confirmLeave = $state(false);
let busy = $state(false);
let error = $state('');

const createHref = $derived(createBandHref($userFanfares));

/** Run a demo action, keeping its error to show. */
async function run(action: () => Promise<void>) {
    if (blockedOffline()) return;
    error = '';
    busy = true;
    try {
        await action();
    } catch (err) {
        error = demoErrorMessage(err);
    } finally {
        busy = false;
    }
}

/** Replace the demo band with a new one. */
function startOver() {
    run(startDemoOver);
}

/** Delete the demo band. */
function leave() {
    run(leaveDemo);
}

/** The menu of the compact banner. */
function select({ value }: { value: string }) {
    if (value === 'start-over') confirmStartOver = true;
    if (value === 'leave') confirmLeave = true;
}
</script>

<!-- Every page of the demo says so, on the status colour so it stands out.
     Built like the e-mail prompt that shares its place: an icon in a tinted
     square, the main action filled, the others as text buttons. Compact on a phone, with its actions in a menu; in full
     once there is the room. The buttons keep the compact text but the app's
     heights: 40px under a mouse, 48px under a finger. The menu button only grows its touch area:
     wider, it would push the text onto more lines. -->
<section
	aria-label={m.demo_bannerLabel()}
	class="flex items-center gap-3 px-4 py-3 border-b border-secondary-200-800 bg-secondary-100-900"
>
	<span aria-hidden="true" class="size-10 shrink-0 rounded-lg bg-secondary-200-800 text-secondary-900-100 flex items-center justify-center">
		<FlaskConical size={20} />
	</span>
	<p class="min-w-0 flex-1 text-sm text-surface-700-300">
		<strong class="font-semibold text-surface-950-50">{m.demo_bannerTitle()}<span class="hidden expanded:inline">.</span></strong>
		<span class="block text-xs expanded:hidden">{m.demo_bannerShort()}</span>
		<span class="hidden expanded:inline">{m.demo_bannerText()}</span>
	</p>
	<div class="hidden expanded:flex items-center gap-1 shrink-0">
		<button type="button" class="btn btn-sm min-h-10 pointer-coarse:min-h-12 hover:preset-tonal" disabled={busy} onclick={() => (confirmStartOver = true)}>
			{m.demo_startOver()}
		</button>
		<button type="button" class="btn btn-sm min-h-10 pointer-coarse:min-h-12 hover:preset-tonal" disabled={busy} onclick={() => (confirmLeave = true)}>
			{m.demo_leave()}
		</button>
	</div>
	{#if mayCreateBand($currentUser)}
		<a href={createHref} class="btn btn-sm min-h-10 pointer-coarse:min-h-12 preset-filled-primary-500 shrink-0">{m.demo_createBand()}</a>
	{/if}
	<div class="expanded:hidden shrink-0">
		<Menu onSelect={select} positioning={{ placement: 'bottom-end' }}>
			<Menu.Trigger
				aria-label={m.demo_menuLabel()}
				disabled={busy}
				class="btn-icon btn-icon-sm relative pointer-coarse:after:absolute pointer-coarse:after:-inset-[11px] hover:preset-tonal"
			>
				<EllipsisVertical size={20} />
			</Menu.Trigger>
			<Portal>
				<Menu.Positioner class="z-50">
					<Menu.Content class="outline-none">
						<Menu.Item value="start-over" class="min-h-12 flex-col !items-start gap-0">
							<Menu.ItemText>{m.demo_startOver()}</Menu.ItemText>
							<span class="text-xs text-surface-600-400">{m.demo_startOverHint()}</span>
						</Menu.Item>
						<Menu.Item value="leave" class="min-h-12 flex-col !items-start gap-0">
							<Menu.ItemText>{m.demo_leave()}</Menu.ItemText>
							<span class="text-xs text-surface-600-400">{m.demo_leaveHint()}</span>
						</Menu.Item>
					</Menu.Content>
				</Menu.Positioner>
			</Portal>
		</Menu>
	</div>
</section>
{#if error}
	<p class="px-4 py-2 text-sm text-error-600-400" role="alert">{error}</p>
{/if}

<ConfirmDialog
	bind:open={confirmStartOver}
	description={m.demo_startOverConfirm()}
	confirmLabel={m.demo_startOver()}
	confirmClass="btn preset-filled-primary-500"
	onConfirm={startOver}
/>
<ConfirmDialog
	bind:open={confirmLeave}
	description={m.demo_leaveConfirm()}
	confirmLabel={m.demo_leave()}
	onConfirm={leave}
/>
