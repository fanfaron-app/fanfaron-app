<script lang="ts">
import { UserRound } from '@lucide/svelte';
import { apiUrl } from '#lib/api.ts';
import { FailedImages } from '#lib/offline/failed-images.ts';
import { offlineImage } from '#lib/offline/image.ts';

interface Props {
    avatar: string | null;
    name: string;
    size?: 'xs' | 'sm' | 'md';
}

const { avatar, name, size = 'sm' }: Props = $props();

const sizeClasses: Record<string, string> = {
    xs: 'w-5 h-5',
    sm: 'w-8 h-8',
    md: 'w-16 h-16',
};
const iconSizes: Record<string, number> = { xs: 12, sm: 16, md: 32 };
const sizeClass = $derived(sizeClasses[size]);
const iconSize = $derived(iconSizes[size]);
const failed = new FailedImages();
</script>

{#if avatar && !failed.has(avatar)}
	<img
		use:offlineImage={apiUrl(avatar)}
		onerror={failed.onerror(avatar)}
		alt="{name} avatar"
		class="{sizeClass} rounded-full object-cover flex-shrink-0"
	/>
{:else}
	<div
		class="{sizeClass} rounded-full bg-surface-200-800 flex items-center justify-center text-surface-400 flex-shrink-0"
	>
		<UserRound size={iconSize} />
	</div>
{/if}
