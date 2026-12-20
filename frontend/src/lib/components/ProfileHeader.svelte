<script lang="ts">
import { ArrowLeft } from '@lucide/svelte';
import { apiUrl } from '#lib/api.ts';
import Tooltip from '#lib/components/Tooltip.svelte';
import { initial } from '#lib/initial.ts';
import { FailedImages } from '#lib/offline/failed-images.ts';
import { offlineGuard } from '#lib/offline/guard.ts';
import { offlineImage } from '#lib/offline/image.ts';
import * as m from '#lib/paraglide/messages.js';
import type { HeaderAction } from '#lib/stores/headerActions.ts';
import { headerAtRest } from '#lib/stores/headerRest.svelte.ts';
import { pageHeader } from '#lib/stores/pageHeader.ts';

interface Props {
    // Master mode (default): fixed title plus the user's identity; ignores the
    // page-header store. Detail mode: reads the active pane's declared header.
    detail?: boolean;
    title?: string;
    name?: string | null;
    avatar?: string | null;
    /** Master mode without the user's identity, which the page shows itself. */
    plain?: boolean;
    /** Detail mode, on a page opened from another detail: its back arrow
     *  stays with two panes, since the master does not lead back to it. */
    nested?: boolean;
}

let {
    detail = false,
    title = '',
    name = null,
    avatar = null,
    plain = false,
    nested = false,
}: Props = $props();
const failed = new FailedImages();

let effectiveTitle = $derived(detail ? $pageHeader.title : title);
let effectiveActions = $derived<HeaderAction[]>(
    detail ? $pageHeader.actions : [],
);
let effectiveBackHref = $derived(detail ? $pageHeader.backHref : null);
let effectiveOnBack = $derived(detail ? $pageHeader.onBack : null);

// As the band's app bar does (BandHeader): MD3 drops the divider under a top app
// bar and lifts its colour while content passes beneath it, which only happens
// on one pane. With two, each header sits above its pane's scroller and keeps
// its divider.
let scrollY = $state(0);
// A page that opens scrolled, as the agenda on today, counts as at its top
// while it stands where it opened (headerRest.svelte.ts).
const lifted = $derived(scrollY > 0 && !headerAtRest());
</script>

<svelte:window bind:scrollY />

<header
	class="safe-bleed-x sticky top-0 z-30 transition-colors expanded:bg-surface-50-950 expanded:border-b expanded:border-surface-200-800 {lifted ? 'bg-surface-100-900' : 'bg-surface-50-950'}"
	style="
		margin-top: calc(-1 * var(--sai-top));
		padding-top: calc(0.75rem + var(--sai-top));
		padding-bottom: 0.75rem;
	"
>
	<div class="flex items-center justify-between gap-2 px-4 min-h-12">
		<div class="flex items-center gap-3 min-w-0">
			{#if detail}
				<!-- Only while the detail replaces the list, or on a page the master
				     does not lead back to: with two panes the master stays alongside. -->
				{#if effectiveOnBack}
					<button
						type="button"
						onclick={effectiveOnBack}
						class="{nested ? '' : 'expanded:hidden'} shrink-0 p-3 -ml-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors"
						aria-label={m.common_back()}
					>
						<ArrowLeft size={24} />
					</button>
				{:else if effectiveBackHref}
					<a
						href={effectiveBackHref}
						class="{nested ? '' : 'expanded:hidden'} shrink-0 p-3 -ml-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors"
						aria-label={m.common_back()}
					>
						<ArrowLeft size={24} />
					</a>
				{/if}
			{:else if plain}
				<!-- The title alone. -->
			{:else if avatar && !failed.has(avatar)}
				<img use:offlineImage={apiUrl(avatar)} onerror={failed.onerror(avatar)} alt={name ?? ''} class="w-10 h-10 rounded-full object-cover shrink-0" />
			{:else}
				<span class="w-10 h-10 rounded-full bg-surface-300-700 flex items-center justify-center text-sm font-bold shrink-0">
					{initial(name ?? '?')}
				</span>
			{/if}
			<div class="min-w-0">
				<h1 class="text-lg font-bold leading-tight truncate min-h-lh">{effectiveTitle}</h1>
				{#if !detail && name}
					<p class="text-xs text-surface-500 truncate">{name}</p>
				{/if}
			</div>
		</div>

		{#if effectiveActions.length > 0}
			<div class="flex items-center shrink-0">
				{#each effectiveActions as action (action.label)}
					{#if action.onclick}
						<Tooltip label={action.label}>
							{#snippet trigger(attrs)}
								<button
									{...attrs}
									use:offlineGuard={!action.offlineSafe}
									type="button"
									class="flex p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors"
									aria-label={action.label}
									onclick={action.onclick}
								>
									<action.icon size={24} />
								</button>
							{/snippet}
						</Tooltip>
					{:else if action.href}
						<Tooltip label={action.label}>
							{#snippet trigger(attrs)}
								<a
									{...attrs}
									use:offlineGuard={!action.offlineSafe}
									href={action.href}
									class="flex p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors"
									aria-label={action.label}
								>
									<action.icon size={24} />
								</a>
							{/snippet}
						</Tooltip>
					{/if}
				{/each}
			</div>
		{/if}
	</div>
</header>
