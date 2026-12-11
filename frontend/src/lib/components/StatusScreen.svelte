<script lang="ts">
import type { Component, Snippet } from 'svelte';

interface Props {
    /** The icon in the round badge. */
    icon: Component<{ size?: number; 'aria-hidden'?: boolean | 'true' }>;
    /** The colour of the badge: neutral for a dead end the user did not
     *  cause, secondary for a passing state, primary for a failure. */
    tone: 'neutral' | 'secondary' | 'primary';
    title: string;
    /** The sentence under the title: what happened, or what to do. */
    message: string;
    /** How the screen is announced when it replaces a loading state: `alert`
     *  for a dead end, `status` for a passing state. None for a page that
     *  loads with it. */
    role?: 'alert' | 'status';
    /** The buttons, full width, the main one first. */
    actions: Snippet;
    /** Shown under the buttons. */
    children?: Snippet;
}

let {
    icon: Icon,
    tone,
    role,
    title,
    message,
    actions,
    children,
}: Props = $props();

const badge = {
    neutral: 'bg-surface-100-900 text-surface-700-300',
    secondary: 'bg-secondary-100-900 text-secondary-800-200',
    primary: 'bg-primary-100-900 text-primary-800-200',
};
</script>

<!-- A screen that stops the user, as an MD3 empty state: an icon, a title, a
     sentence and the ways out. Used by the error page and by the screens that
     share its look. -->
<div class="mx-auto w-full max-w-sm flex flex-col items-center gap-6 text-center">
	<p class="size-20 rounded-full flex items-center justify-center {badge[tone]}">
		<Icon size={36} aria-hidden="true" />
	</p>
	<!-- Only the words are announced, not the buttons. -->
	<div {role} class="space-y-2">
		<h1 class="h4">{title}</h1>
		<p class="text-surface-700-300">{message}</p>
	</div>
	<div class="w-full flex flex-col gap-3">
		{@render actions()}
	</div>
	{@render children?.()}
</div>
