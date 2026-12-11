<script lang="ts">
import { Globe } from '@lucide/svelte';
import BandAvatar from '#lib/components/BandAvatar.svelte';
import DemoTag from '#lib/components/DemoTag.svelte';
import Sheet from '#lib/components/Sheet.svelte';
import { scopeEntries } from '#lib/nav.ts';
import * as m from '#lib/paraglide/messages.js';
import { scopeSwitcher } from '#lib/stores/scopeSwitcher.svelte.ts';
import { page } from '$app/state';

interface FanfareOption {
    name: string;
    slug: string;
    logo: string | null;
    role?: string;
    is_demo?: boolean;
}

interface Props {
    fanfares: FanfareOption[];
    scope: string;
}

const { fanfares, scope }: Props = $props();

const entries = $derived(scopeEntries(fanfares, scope, page.url.pathname));

function close() {
    scopeSwitcher.open = false;
}

let list: HTMLElement | undefined = $state();

/** The band shown takes the focus as the sheet opens. */
function currentBand(): HTMLElement | null {
    return list?.querySelector<HTMLElement>('[aria-current="page"]') ?? null;
}
</script>

<!-- A sheet from the bottom of the screen: the band entry that opens it sits
     in the bottom bar, so the list comes out of the same place. -->
<Sheet
	bind:open={scopeSwitcher.open}
	title={m.common_switchBand()}
	bleed
	initialFocusEl={currentBand}
>
	<div bind:this={list} class="flex flex-col">
		{#each entries as entry (entry.scope)}
			<a
				href={entry.href}
				onclick={close}
				aria-current={entry.current ? 'page' : undefined}
				class="flex items-center gap-3 px-4 py-3 hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors {entry.current ? 'bg-surface-200-800' : ''}"
			>
				{#if !entry.band}
					<span class="w-10 h-10 rounded-full bg-surface-300-700 flex items-center justify-center shrink-0">
						<Globe size={20} />
					</span>
				{:else}
					<BandAvatar logo={entry.band.logo} name={entry.band.name} size={40} />
				{/if}
				<span class="truncate {entry.current ? 'font-semibold text-primary-800-200' : ''}">{entry.band?.name ?? m.nav_allBands()}</span>
				{#if entry.band?.is_demo}
					<DemoTag class="shrink-0" />
				{/if}
			</a>
		{/each}
	</div>
</Sheet>
