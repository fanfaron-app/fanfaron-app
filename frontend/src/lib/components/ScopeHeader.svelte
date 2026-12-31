<script lang="ts">
import { ArrowLeft, Plus } from '@lucide/svelte';
import BandStack from '#lib/components/BandStack.svelte';
import HeaderActionButton from '#lib/components/HeaderActionButton.svelte';
import HeaderSearchButton from '#lib/components/HeaderSearchButton.svelte';
import HeaderSearchField from '#lib/components/HeaderSearchField.svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import { ALL_SCOPE, onRoster, sectionHref } from '#lib/nav.ts';
import { writeGuard } from '#lib/offline/guard.ts';
import * as m from '#lib/paraglide/messages.js';
import { userFanfares } from '#lib/stores/auth.ts';
import type { HeaderAction, HeaderSearch } from '#lib/stores/headerActions.ts';
import { headerAtRest } from '#lib/stores/headerRest.svelte.ts';

interface Props {
    title: string;
    /** Gets the click, whose button a menu can open under. */
    onCreate?: (event: MouseEvent) => void;
    createLabel?: string;
    /** Back arrow target (e.g. drilling out of an opened setlist). */
    backHref?: string | null;
    /** Trailing action links (e.g. "Edit setlist"). */
    actions?: HeaderAction[];
    /** Subtitle under the title; defaults to the "all bands" label. */
    subtitle?: string | null;
    /** A search the header opens in place of its title. */
    search?: HeaderSearch | null;
}

const {
    title,
    onCreate,
    createLabel,
    backHref = null,
    actions = [],
    subtitle = null,
    search = null,
}: Props = $props();

// The aggregated scope has no single band, so the leading slot (mobile only)
// shows a stack of the logos of the bands the user plays in — the mono
// BandHeader shows the current band logo in the same slot. From 600 the rail
// shows the stack at its top, so the slot stays empty.
const bands = $derived(
    $userFanfares.filter((f) => !f.is_pending).filter(onRoster),
);

// Mirrors BandHeader: the divider gives way to a lifted container colour, and
// only on mobile, where content actually scrolls under the bar.
let scrollY = $state(0);
// A page that opens scrolled, as the agenda on today, counts as at its top
// while it stands where it opened (headerRest.svelte.ts).
const lifted = $derived(scrollY > 0 && !headerAtRest());

// The month headings of the lists stick under the header, at --header-height.
// BandHeader sets it in the mono scope; this header does it in the aggregated
// one. A hidden header (the master behind an open detail) measures 0 and must
// not overwrite the visible one.
let headerHeight = $state(0);
$effect(() => {
    if (headerHeight > 0) {
        document.documentElement.style.setProperty(
            '--header-height',
            `${headerHeight}px`,
        );
    }
});
</script>

<svelte:window bind:scrollY />

<header
	bind:clientHeight={headerHeight}
	class="vt-header safe-bleed-x sticky top-0 z-30 pb-3 transition-colors expanded:bg-surface-50-950 expanded:border-b expanded:border-surface-200-800 {lifted ? 'bg-surface-100-900' : 'bg-surface-50-950'}"
	style="
		margin-top: calc(-1 * var(--sai-top));
		padding-top: calc(0.75rem + var(--sai-top));
	"
>
	<div class="flex items-center justify-between gap-2 min-h-12 max-w-3xl mx-auto px-4">
		{#if search?.open}
			<HeaderSearchField {search} />
		{:else}
		<div class="flex items-center gap-3 min-w-0">
			{#if backHref}
				<a
					href={backHref}
					aria-label={m.common_back()}
					class="shrink-0 -ml-2 p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors press-instant"
				>
					<ArrowLeft size={24} />
				</a>
			{:else if bands.length > 0}
				<!-- Below 600 only: from 600 the stack heads the rail. The band
				     is switched from the bottom bar, so the stack only leads home. -->
				<a
					href={sectionHref(ALL_SCOPE, 'activity')}
					aria-label={m.nav_allBands()}
					class="relative touch-target medium:hidden shrink-0 flex active:opacity-80 transition-opacity press-instant"
				>
					<BandStack {bands} />
				</a>
			{/if}
			<div class="min-w-0">
				<h1 class="text-lg font-bold leading-tight truncate min-h-lh">{title}</h1>
				<p class="text-xs text-surface-500 truncate">{subtitle ?? m.nav_allBands()}</p>
			</div>
		</div>
		<div class="flex items-center shrink-0">
			{#if search}
				<HeaderSearchButton search={search} />
			{/if}
			{#each actions as action (action.label)}
				<HeaderActionButton {action} />
			{/each}
			{#if onCreate}
				<Tooltip label={createLabel ?? ''}>
					{#snippet trigger(attrs)}
						<button
							{...attrs}
							use:writeGuard
							type="button"
							onclick={onCreate}
							aria-label={createLabel}
							aria-haspopup="dialog"
							class="hidden expanded:flex shrink-0 p-3 rounded hover:bg-surface-200-800 active:bg-surface-300-700 transition-colors press-instant"
						>
							<Plus size={24} />
						</button>
					{/snippet}
				</Tooltip>
			{/if}
		</div>
		{/if}
	</div>
</header>
