<script lang="ts">
import type { Wrench } from '@lucide/svelte';
import type { Snippet } from 'svelte';

// Full-screen overlay over an app that cannot be used for now: maintenance, or
// a version the API no longer serves. The root layout makes the app under it
// inert.

interface Props {
    icon: typeof Wrench;
    title: string;
    body: string;
    /** The way out: one or two buttons or links. */
    children: Snippet;
}

let { icon: Icon, title, body, children }: Props = $props();

let screen = $state<HTMLDivElement>();

// The screen itself takes the focus, not its button: a screen reader reads it
// out, and no focus ring shows before the user does anything.
$effect(() => {
    screen?.focus();
});
</script>

<div
	bind:this={screen}
	tabindex="-1"
	class="fixed inset-0 z-[80] bg-surface-50-950 flex items-center justify-center p-8 outline-none"
	role="alertdialog"
	aria-modal="true"
	aria-labelledby="blocking-screen-title"
	aria-describedby="blocking-screen-body"
>
	<div class="flex flex-col items-center text-center gap-6 max-w-md">
		<Icon size={56} class="opacity-60 text-primary-800-200" aria-hidden="true" />
		<h1 id="blocking-screen-title" class="text-2xl font-bold">{title}</h1>
		<p id="blocking-screen-body" class="text-surface-600-400">{body}</p>
		<div class="flex flex-wrap justify-center gap-3">
			{@render children()}
		</div>
	</div>
</div>
