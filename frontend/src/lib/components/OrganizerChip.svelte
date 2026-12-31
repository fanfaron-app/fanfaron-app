<script lang="ts">
import { X } from '@lucide/svelte';
import Avatar from '#lib/components/Avatar.svelte';
import * as m from '#lib/paraglide/messages.js';

interface Props {
    name: string;
    avatar: string | null;
    // Omitted where the viewer may read the line-up but not change it: the chip
    // then renders as plain text rather than a button that goes nowhere.
    onremove?: () => void;
}

const { name, avatar, onremove }: Props = $props();
</script>

<!-- A Material 3 input chip: 32px high (48px under a finger), the avatar
     tucked against its start, the remove cross at its end. The Add button
     beside it matches its height (see ArrangerField and the event pages). -->
{#if onremove}
	<!-- The label says what a tap does, after the name the chip shows. -->
	<button
		type="button"
		aria-label="{name}, {m.common_remove()}"
		class="relative touch-target inline-flex h-8 max-w-full items-center gap-1.5 rounded-full preset-filled-primary-500 pl-1 pr-2 text-sm"
		onclick={onremove}
	>
		<Avatar {avatar} {name} size="xs" />
		<span class="truncate">{name}</span>
		<X size={16} class="shrink-0" />
	</button>
{:else}
	<span class="inline-flex h-8 max-w-full items-center gap-1.5 rounded-full preset-filled-primary-500 pl-1 pr-3 text-sm">
		<Avatar {avatar} {name} size="xs" />
		<span class="truncate">{name}</span>
	</span>
{/if}
