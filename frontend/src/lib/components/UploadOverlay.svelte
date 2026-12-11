<script lang="ts">
import { Progress } from '@skeletonlabs/skeleton-svelte';
import {
    type UploadTracker,
    uploadLabel,
} from '#lib/upload-progress.svelte.ts';

interface Props {
    tracker: UploadTracker | undefined;
    /** Ring only, where there is no room for a line of text. */
    label?: boolean;
    /** Backdrop and ring colour: the veil has to hide whatever it covers. */
    class?: string;
}

const { tracker, label = true, class: className = '' }: Props = $props();
</script>

<!-- Laid over the frame rather than swapping its contents: a ring plus one line
     is not the height of an icon plus two, and the hint line is optional, so a
     real swap would resize the frame and shift everything below it — the one
     thing this is meant to avoid. The caller owns the positioning context and
     must place this outside any disabled Skeleton component, which fades its
     whole subtree to half opacity. -->
{#if tracker?.visible}
	<div class="absolute inset-0 flex items-center justify-center pointer-events-none {className}">
		{#if tracker.percent != null}
			<!-- w-fit: Skeleton stretches a progress root to full width, which
			     would leave the ring pinned to the left edge. -->
			<Progress value={tracker.percent} class="w-fit flex flex-col items-center gap-2">
				<Progress.Circle class="progress-ring">
					<Progress.CircleTrack class="stroke-current opacity-25" />
					<Progress.CircleRange class="stroke-current transition-[stroke-dashoffset] duration-200 ease-out" />
				</Progress.Circle>
				{#if label}
					<Progress.Label class="text-xs text-surface-600-400">{uploadLabel(tracker)}</Progress.Label>
				{/if}
			</Progress>
		{:else}
			<!-- Zag draws no ring without a value, so the indeterminate one is
			     ours. role=status announces the phase once, where the branch
			     above carries a progressbar role of its own. -->
			<div class="flex flex-col items-center gap-2" role="status">
				<span class="size-9 rounded-full border-4 border-current/25 border-t-current animate-spin"></span>
				{#if label}
					<span class="text-xs text-surface-600-400">{uploadLabel(tracker)}</span>
				{/if}
			</div>
		{/if}
	</div>
{/if}
