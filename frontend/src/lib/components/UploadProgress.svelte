<script lang="ts">
import { Progress } from '@skeletonlabs/skeleton-svelte';
import {
    type UploadTracker,
    uploadLabel,
} from '#lib/upload-progress.svelte.ts';

interface Props {
    tracker: UploadTracker;
    class?: string;
}

const { tracker, class: className = '' }: Props = $props();

// MD3 keeps the same track through all three phases so a determinate upload
// turning into server-side work doesn't read as a different widget appearing.
const label = $derived(uploadLabel(tracker));
</script>

{#if tracker.visible}
	<Progress value={tracker.percent} class="progress-indeterminate space-y-1.5 {className}">
		<Progress.Label class="text-xs text-surface-600-400">{label}</Progress.Label>
		<Progress.Track class="h-1 w-full overflow-hidden rounded-full bg-surface-200-800">
			<Progress.Range class="h-full rounded-full bg-primary-500 transition-[width] duration-200 ease-out" />
		</Progress.Track>
	</Progress>
{/if}
