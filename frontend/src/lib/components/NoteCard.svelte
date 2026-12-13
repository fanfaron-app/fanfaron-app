<script lang="ts">
import { ChevronDown, ChevronUp, type LucideIcon } from '@lucide/svelte';
import { type Snippet, tick, untrack } from 'svelte';
import { animateHeight } from '#lib/fold-motion.ts';
import { rememberFold, wasUnfolded } from '#lib/note-folds.ts';
import * as m from '#lib/paraglide/messages.js';

/** Notes of an event in a card, folded when they are long.
 *
 *  Outlined for the notes every musician reads, filled for the private ones,
 *  so whoever writes there sees at a glance that they are not for everyone.
 *  A long note stops at FOLD_HEIGHT and fades out, with a button to read the
 *  rest. The caller keys the card on the event. A note unfolded on this
 *  device stays unfolded on the next visit, until its text changes. */

interface Props {
    title: string;
    /** Who reads these notes, after the title. */
    readers?: string;
    icon: LucideIcon;
    filled?: boolean;
    /** Which note this is, as `<event>:<kind>`, and its text: to keep it
     *  unfolded on this device. */
    remember?: { note: string; text: string };
    children: Snippet;
}

const {
    title,
    readers,
    icon: Icon,
    filled = false,
    remember,
    children,
}: Props = $props();

/** The height a long note is cut at, in pixels. Keep in step with
 *  `.note-cut` below. */
const FOLD_HEIGHT = 160;
/** A note only folds when it hides at least two more lines: cutting a line
 *  or two would cost a tap for nothing. */
const FOLD_MARGIN = 48;

const uid = $props.id();
let contentHeight = $state(0);
// Read once: the caller builds a new card for each event.
let folded = $state(
    untrack(() => !(remember && wasUnfolded(remember.note, remember.text))),
);

let body: HTMLDivElement | undefined = $state();

/** Fold or unfold the note, and keep it so on this device. Its height moves
 *  between the cut and the whole note. */
async function toggle() {
    const from = body?.offsetHeight ?? 0;
    folded = !folded;
    if (remember) rememberFold(remember.note, remember.text, !folded);
    await tick();
    if (body) animateHeight(body, from);
}
const long = $derived(contentHeight > FOLD_HEIGHT + FOLD_MARGIN);
const cut = $derived(long && folded);
</script>

<section
	class="space-y-2 rounded-container px-4 pt-3.5 {filled ? 'preset-filled-surface-100-900' : 'border border-surface-200-800'} {long ? 'pb-0.5' : 'pb-3.5'}"
	aria-labelledby="{uid}-title"
>
	{#snippet heading()}
		<Icon size={16} class="shrink-0 text-surface-600-400" aria-hidden="true" />
		{title}
		{#if readers}
			<span class="font-medium text-surface-600-400">· {readers}</span>
		{/if}
	{/snippet}
	<!-- A long note also folds and unfolds from its title, as an accordion
	     does. The negative margins give the title the card's padding as a
	     wider target, without moving it. -->
	<h2 id="{uid}-title" class="text-sm font-semibold">
		{#if long}
			<button
				type="button"
				class="relative -mx-4 -mt-3.5 flex w-[calc(100%+2rem)] items-center gap-2 rounded-t-container px-4 pt-3.5 text-left button-press"
				aria-expanded={!folded}
				aria-controls="{uid}-body"
				onclick={toggle}
			>
				{@render heading()}
			</button>
		{:else}
			<span class="flex items-center gap-2">{@render heading()}</span>
		{/if}
	</h2>
	<!-- The fade is a mask, not a gradient painted over the text: it works on
	     either card colour and in both themes. The prefixed copy is for older
	     Android WebViews. A link reached with the keyboard unfolds the note, so
	     the focus never lands out of sight; a tap on a link does not. Only a
	     cut note hides its overflow: a wide table can still scroll. -->
	<div
		bind:this={body}
		id="{uid}-body"
		class:note-cut={cut}
		onfocusin={(event) => {
			if ((event.target as Element).matches(':focus-visible') && folded) toggle();
		}}
	>
		<div bind:offsetHeight={contentHeight}>
			{@render children()}
		</div>
	</div>
	{#if long}
		<button
			type="button"
			class="relative -ml-2.5 inline-flex min-h-12 items-center gap-1 rounded-full px-2.5 text-sm font-semibold text-primary-800-200 button-press"
			aria-expanded={!folded}
			aria-controls="{uid}-body"
			onclick={toggle}
		>
			{#if folded}
				<ChevronDown size={18} aria-hidden="true" />
				{m.eventDetail_showMore()}
			{:else}
				<ChevronUp size={18} aria-hidden="true" />
				{m.eventDetail_showLess()}
			{/if}
		</button>
	{/if}
</section>

<style>
	/* A long note, folded: cut at FOLD_HEIGHT and faded out. The fade is a
	   mask, so it works on either card colour; the prefixed copy is for older
	   Android WebViews. */
	.note-cut {
		max-height: 160px;
		overflow: hidden;
		-webkit-mask-image: linear-gradient(to bottom, black calc(100% - 3.5rem), transparent);
		mask-image: linear-gradient(to bottom, black calc(100% - 3.5rem), transparent);
	}
</style>
