<script lang="ts">
import { Maximize2, UserRound, X } from '@lucide/svelte';
import { Dialog, Portal } from '@skeletonlabs/skeleton-svelte';
import { apiUrl } from '#lib/api.ts';
import { closeOnBack } from '#lib/close-on-back.svelte.ts';
import { FailedImages } from '#lib/offline/failed-images.ts';
import { offlineImage } from '#lib/offline/image.ts';
import * as m from '#lib/paraglide/messages.js';
import { afterNavigate } from '$app/navigation';

// A member's photo, round, that opens full screen when tapped. The full-screen
// photo sits above everything, so it can open over the member card. Closing it
// does not close what is below.
interface Props {
    avatar: string;
    name: string;
    size: 'md' | 'lg';
}

const { avatar, name, size }: Props = $props();

const sizes = {
    md: {
        photo: 'size-16',
        badge: '-right-0.5 -bottom-0.5 size-6',
        icon: 12,
        fallback: 32,
    },
    lg: {
        photo: 'size-28',
        badge: 'right-0.5 bottom-0.5 size-7',
        icon: 14,
        fallback: 56,
    },
};
const look = $derived(sizes[size]);
const failed = new FailedImages();

let open = $state(false);

// The photo closes when the page changes, for example when another musician
// is picked.
afterNavigate(() => {
    open = false;
});

// Back closes the photo, and only the photo when it is over the member card.
closeOnBack(
    () => open,
    () => {
        open = false;
    },
);
</script>

<!-- A photo that does not load has nothing to show full screen. -->
{#if failed.has(avatar)}
	<div class="{look.photo} shrink-0 rounded-full bg-surface-200-800 grid place-items-center text-surface-500" aria-hidden="true">
		<UserRound size={look.fallback} />
	</div>
{:else}
	<button
		type="button"
		class="relative shrink-0 rounded-full press-instant"
		aria-label={m.memberPeek_showPhoto()}
		onclick={() => (open = true)}
	>
		<img use:offlineImage={apiUrl(avatar)} onerror={failed.onerror(avatar)} alt="" class="{look.photo} rounded-full object-cover" />
		<span class="absolute {look.badge} rounded-full bg-surface-50-950 border-2 border-surface-100-900 grid place-items-center" aria-hidden="true">
			<Maximize2 size={look.icon} />
		</span>
	</button>
{/if}

<Dialog
	{open}
	onOpenChange={(details) => {
		open = details.open;
	}}
>
	<Portal>
		<Dialog.Positioner class="fixed inset-0 z-[60]">
			<Dialog.Content class="size-full bg-black text-white flex flex-col pt-[var(--sai-top)] pb-[var(--sai-bottom)]">
				<div class="flex items-center gap-2 h-16 px-2 shrink-0">
					<Dialog.CloseTrigger class="btn-icon text-white hover:bg-white/10" aria-label={m.memberPeek_closePhoto()}>
						<X size={22} />
					</Dialog.CloseTrigger>
					<Dialog.Title role="heading" aria-level={2} class="text-lg font-semibold truncate">{name}</Dialog.Title>
				</div>
				<!-- The photo fills the space below the bar and keeps its
				     proportions. A percentage max-height did not work here. While
				     it loads, the grey placeholder would cover the whole screen,
				     so it stays black. -->
				<div class="flex-1 min-h-0 relative">
					<img
						use:offlineImage={apiUrl(avatar)}
						alt={name}
						class="absolute inset-0 size-full object-contain [&.image-loading]:bg-transparent!"
					/>
				</div>
			</Dialog.Content>
		</Dialog.Positioner>
	</Portal>
</Dialog>
