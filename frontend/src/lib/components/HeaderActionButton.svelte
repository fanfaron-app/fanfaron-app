<script lang="ts">
import PendingSpinner from '#lib/components/PendingSpinner.svelte';
import Tooltip from '#lib/components/Tooltip.svelte';
import { controlGuard } from '#lib/offline/guard.ts';
import type { HeaderAction } from '#lib/stores/headerActions.ts';

interface Props {
    action: HeaderAction;
}

const { action }: Props = $props();

// Single-pane visibility: an explicit `primary` flag wins; otherwise onclick
// actions show and href actions hide — navigation lives in the FAB and the
// More sheet until the panes split at 840, where every action gets a header
// button.
const visibility = $derived(
    (action.primary ?? !action.href) ? 'flex' : 'hidden',
);
// One guard on the element: offline only for an action allowed in a
// read-only band, offline or read-only otherwise.
const guardOptions = $derived({
    enabled: !action.offlineSafe,
    readOnly: !action.allowedWhenReadOnly,
});
const tint = $derived(
    action.pressed
        ? 'bg-surface-200-800'
        : 'hover:bg-surface-200-800 active:bg-surface-300-700',
);
</script>

{#snippet badge()}
	{#if action.badge}
		<span class="badge-icon preset-filled-primary-500 absolute top-1 right-1 text-[10px] size-4.5 !p-0" aria-hidden="true">
			{action.badge}
		</span>
	{/if}
{/snippet}

<!-- One action of a top app bar: a link, a button, or a toggle. -->
<Tooltip label={action.label}>
	{#snippet trigger(attrs)}
		{#if action.href}
			<a
				{...attrs}
				use:controlGuard={guardOptions}
				href={action.href}
				class="{visibility} expanded:flex relative p-3 rounded transition-colors press-instant {tint}"
				aria-label={action.label}
			>
				<action.icon size={24} />
				{@render badge()}
			</a>
		{:else if action.onclick}
			<button
				{...attrs}
				use:controlGuard={guardOptions}
				type="button"
				class="{visibility} expanded:flex relative p-3 rounded transition-colors press-instant {tint}"
				aria-label={action.label}
				aria-pressed={action.pressed}
				aria-haspopup={action.opensDialog ? 'dialog' : undefined}
				aria-busy={action.pending || undefined}
				onclick={action.pending ? undefined : action.onclick}
			>
				<PendingSpinner pending={!!action.pending} size={24}><action.icon size={24} /></PendingSpinner>
				{@render badge()}
			</button>
		{/if}
	{/snippet}
</Tooltip>
