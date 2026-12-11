<script lang="ts">
import type { LucideIcon } from '@lucide/svelte';
import type { Snippet } from 'svelte';
import { fillRemaining } from '#lib/fill-remaining.ts';

interface Props {
    icon: LucideIcon;
    message: string;
    children?: Snippet;
}

const { icon: Icon, message, children }: Props = $props();
</script>

<!-- Centred in the space left under the header, on a phone as on a wide screen. -->
<!-- On the page background, the message passes 4.5:1 in both modes. The icon
     is only decoration and stays faint. -->
<div use:fillRemaining class="flex flex-col items-center justify-center text-center text-surface-600-400 gap-4 py-12">
	<Icon size={56} class="text-surface-400 opacity-50" />
	<p class="text-lg">{message}</p>
	{#if children}
		{@render children()}
	{/if}
</div>
